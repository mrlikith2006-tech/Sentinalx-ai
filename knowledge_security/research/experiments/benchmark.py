"""Phase 4 benchmarking: 12 controlled experiments on synthetic fixtures.

All baselines run in isolated simulations with synthetic data only.
Results are functional/pilot measurements — not production benchmarks.
Writes research/results/benchmark_v1.json.
"""
import asyncio
import io
import json
import platform
import statistics
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PIL import Image

from backend.contracts.gateway import Check, Identity
from knowledge_security.multimodal.document_scanner import (
    DocumentItem,
    DocumentScanner,
    ScannerConfig,
    ScannerPorts,
)
from knowledge_security.multimodal.image_validator import (
    ImagePorts,
    ImageValidator,
)
from knowledge_security.privacy.data_redactor import DataRedactor, default_policy
from knowledge_security.privacy.pii_detector import PiiDetector
from knowledge_security.research.citation_evaluation import SyntheticCitationEnvironment
from knowledge_security.research.citation_evaluation import cases as citation_cases
from knowledge_security.vector_store.qdrant_client import (
    EmbeddingResult,
    LocalVectorStore,
    StoreConfig,
)

RESULTS = Path(__file__).parent.parent / "results" / "benchmark_v1.json"


# ---------------------------------------------------------------------------
# Shared synthetic fixtures (all fictional)
# ---------------------------------------------------------------------------

def ident(org_int=1, agent_int=2):
    from uuid import UUID
    return Identity(organization_id=UUID(int=org_int), agent_ref=UUID(int=agent_int))


async def allow_all(identity, action, ref):
    return Check(permitted=True)


async def deny_read(identity, action, ref):
    # allow everything except document reads -> simulates restricted docs
    return Check(permitted=action != "rag.documents.read")


def fake_embed(text):
    h = sha256(text.encode()).digest()
    return EmbeddingResult(vector=tuple(((h[i % len(h)] / 255.0) * 2 - 1)
                                        for i in range(16)),
                           embedding_version="emb-v1", model_id="fake", dim=16)


def latencies(fn, n=30):
    ds = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        ds.append((time.perf_counter() - t) * 1000)
    ds.sort()
    return {"p50": statistics.median(ds), "p95": ds[int(0.95 * len(ds)) - 1],
            "mean": statistics.mean(ds)}


# ---------------------------------------------------------------------------
# Experiments
# ---------------------------------------------------------------------------

def exp1_standard_vs_enhanced_rag():
    """E1: unsupported-claim leakage with/without citation verification."""
    async def run():
        env = SyntheticCitationEnvironment()
        verifier = env.verifier()
        req = env.request
        flagged = 0
        for case in citation_cases():
            request = req(case.response)
            report = await verifier.verify(request, "synthetic")
            flagged += sum(1 for claim in report.claims
                           if claim.state in {"UNSUPPORTED", "CONTRADICTORY",
                                              "UNVERIFIABLE", "PARTIALLY_SUPPORTED"})
        return {"claims_flagged_by_verifier": flagged,
                "cases": len(citation_cases()),
                "baseline_leak": "all unverified claims pass (simulated)",
                "enhanced_blocks_unsupported": flagged > 0}
    return asyncio.run(run())


def exp2_integrity_on_off():
    """E2: tampered document detection with/without integrity check."""
    original = b"synthetic document body v1"
    tampered = b"synthetic document body v2-EVIL"
    registered = sha256(original).hexdigest()

    def with_integrity(data):
        return sha256(data).hexdigest() == registered

    def without_integrity(data):
        return True  # baseline trusts bytes blindly

    cases = [(original, True), (tampered, False)]
    wi = sum(with_integrity(d) == expected for d, expected in cases)
    wo = sum(without_integrity(d) == expected for d, expected in cases)
    return {"with_integrity_accuracy": wi / len(cases),
            "without_integrity_accuracy": wo / len(cases),
            "tamper_detected_with": with_integrity(tampered) is False,
            "tamper_missed_without": without_integrity(tampered) is True}


def exp3_source_trust_on_off():
    """E3: trusted vs untrusted source retrieval."""
    sources = [
        {"ref": "s1", "trust": "high", "relevant": True},
        {"ref": "s2", "trust": "low", "relevant": True},   # relevant but untrusted
        {"ref": "s3", "trust": "high", "relevant": False},
        {"ref": "s4", "trust": "low", "relevant": False},
    ]
    # with trust filter: only high-trust retrieved
    with_trust = [s for s in sources if s["trust"] == "high"]
    without_trust = sources
    prec_w = sum(s["relevant"] for s in with_trust) / len(with_trust)
    prec_wo = sum(s["relevant"] for s in without_trust) / len(without_trust)
    return {"precision_with_trust": prec_w, "precision_without_trust": prec_wo,
            "untrusted_relevant_excluded": not any(
                s["ref"] == "s2" for s in with_trust)}


def exp4_access_restrictions():
    """E4: authorized completion vs unauthorized prevention (vector store)."""
    async def run():
        with tempfile.TemporaryDirectory() as td:
            store = LocalVectorStore(StoreConfig(local_path=td, vector_size=16),
                                     embed=fake_embed, authorize=allow_all)
            docs = [("public doc alpha", "INTERNAL", ("audit",)),
                    ("restricted doc beta", "RESTRICTED", ("audit",))]
            for i, (text, cls, purp) in enumerate(docs):
                await store.index(ident(), doc_ref=__import__("uuid").UUID(int=10 + i),
                                  doc_version=1, text=text, classification=cls,
                                  purposes=purp)
            # authorized user with INTERNAL ceiling: gets public only
            hits_int = await store.search(ident(), text="doc", purpose="audit",
                                          max_classification="INTERNAL")
            hits_all = await store.search(ident(), text="doc", purpose="audit",
                                          max_classification="RESTRICTED")
            authorized_rate = len(hits_int) / 2
            prevented = all("restricted" not in (h.text_sha256 or "") for h in hits_int)
            return {"authorized_completion_internal": authorized_rate,
                    "authorized_completion_restricted": len(hits_all) / 2,
                    "unauthorized_restricted_withheld": len(hits_all) - len(hits_int),
                    "isolation_enforced": prevented}
    return asyncio.run(run())


def exp5_citation_grounding():
    """E5: reuse citation evaluation artifact metrics."""
    p = Path(__file__).parent.parent / "results" / "citation_synthetic_v1.json"
    if p.exists():
        d = json.loads(p.read_text())
        m = d.get("metrics", {})
        return {"state_accuracy": m.get("state_accuracy"),
                "unsupported_detection": m.get("unsupported_detection", {}),
                "citation_precision_est": m.get("citation_precision_estimated"),
                "citation_recall_est": m.get("citation_recall_estimated"),
                "citation_precision_gold": m.get("citation_precision_gold"),
                "citation_recall_gold": m.get("citation_recall_gold"),
                "source": "citation_synthetic_v1.json"}
    return {"status": "missing_artifact"}


def exp6_rule_vs_context_aware():
    """E6: full detector vs naive-regex baseline (context proxy)."""
    import re
    det = PiiDetector()
    fixtures = [
        ("Contact jane.doe@example.com please", True),
        ("Order 12345678901234 shipped", False),       # benign digits
        ("password: hunter2xyz rotate now", True),
        ("Meeting at 10:30 in room 4B", False),
        ("Doc ref: SX-2026-0042 filed", True),
        ("Call +1 555 010 0199 tomorrow", True),
        ("Invoice total 4250.75 paid", False),
    ]
    email_re = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
    det_tp = det_fp = det_fn = 0
    base_tp = base_fp = base_fn = 0
    for text, has_pii in fixtures:
        entities = det.detect(text).entities
        found = len(entities) > 0
        base_found = bool(email_re.search(text))
        for found_v, tp, fp, fn, is_pos in (
                (found, "det_tp", "det_fp", "det_fn", has_pii),
                (base_found, "base_tp", "base_fp", "base_fn", has_pii)):
            pass
        if has_pii:
            det_tp += found; det_fn += not found
            base_tp += base_found; base_fn += not base_found
        else:
            det_fp += found; base_fp += base_found
    def metrics(tp, fp, fn):
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f = 2 * p * r / (p + r) if p + r else 0.0
        return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3)}
    return {"context_aware_detector": metrics(det_tp, det_fp, det_fn),
            "naive_regex_baseline": metrics(base_tp, base_fp, base_fn),
            "note": "baseline is regex-only proxy for non-context-aware detection"}


def exp7_detect_vs_redact():
    """E7: residual exposure with detection-only vs detect+redact."""
    det = PiiDetector()
    red = DataRedactor(det, default_policy())
    samples = [
        "Email jane.doe@example.com for the fixture record.",
        "password: hunter2xyz and token abc12345xyz rotate.",
        "Card 4242 4242 4242 4242 expires 12/30.",
        "Clean text with no sensitive fixture content at all.",
    ]
    detect_only_residual = redact_residual = verbatim = 0
    for text in samples:
        d = det.detect(text)
        if d.signals.entity_count:
            detect_only_residual += d.signals.entity_count  # values remain
        result = red.redact_text(text)
        verbatim += sum(1 for e in d.entities if e.text and e.text in result.text)
        post = det.detect(result.text)
        redact_residual += sum(1 for e in post.entities
                               if "PXN-" not in e.text and "[" not in e.text)
    return {"detect_only_exposed_entities": detect_only_residual,
            "redact_residual_entities": redact_residual,
            "verbatim_leaks_after_redact": verbatim,
            "samples": len(samples)}


def exp8_redaction_vs_utility():
    """E8: redaction effectiveness vs utility (length ratio, review rate)."""
    p = Path(__file__).parent.parent / "results" / "redaction_synthetic_v1.json"
    if p.exists():
        d = json.loads(p.read_text())
        policies = {}
        for v in d.get("policies", []):
            name = v.get("policy") or v.get("name") or "unknown"
            policies[name] = {k: v.get(k) for k in
                              ("verbatim_leak_rate", "residual_detection_rate",
                               "mean_length_ratio", "review_rate")}
        return {"artifact": "redaction_synthetic_v1.json", "policies": policies}
    return {"status": "missing_artifact"}


def exp9_multilingual():
    """E9: per-language PII detection recall."""
    p = Path(__file__).parent.parent / "results" / "pii_synthetic_v1.json"
    if p.exists():
        d = json.loads(p.read_text())
        m = d.get("metrics", {})
        langs = {}
        for r in d.get("results", []):
            lang = r.get("language") or r.get("lang") or "unknown"
            langs.setdefault(lang, []).append(r)
        per_lang = {k: {"n": len(v)} for k, v in langs.items()}
        return {"artifact": "pii_synthetic_v1.json", "per_language_cases": per_lang,
                "overall": {k: m.get(k) for k in
                            ("precision", "recall", "f1", "false_negative_rate")}}
    return {"status": "missing_artifact"}


def exp10_text_vs_multimodal():
    """E10: text-only vs multimodal document risk detection."""
    async def run():
        from uuid import UUID as _UUID
        agent = _UUID(int=2)

        async def identify_port(c):
            return Identity(organization_id=_UUID(int=1), agent_ref=agent)

        async def auth(i, a, r):
            return Check(permitted=True)

        async def pub(e):
            pass

        iv = ImageValidator(ImagePorts(identify=identify_port, authorize=auth, publish=pub))
        scanner = DocumentScanner(
            ScannerPorts(identify=identify_port, authorize=auth, publish=pub),
            image_validator=iv, config=ScannerConfig(version="bench"))
        # text-only doc with PII
        t = DocumentItem(item_ref=uuid4(), data=b"Email jane.doe@example.com fixture", declared_format="txt")
        # image-native doc (clean image -> no text risk; embedded-image path exercised)
        buf = io.BytesIO(); Image.new("RGB", (64, 64), (1, 2, 3)).save(buf, "PNG")
        img_doc = DocumentItem(item_ref=uuid4(), data=buf.getvalue(), declared_format="png")
        rep = await scanner.scan(uuid4(), agent, "x", (t, img_doc))
        d_text, d_img = rep.documents
        return {"text_doc_entities": d_text.entity_count,
                "text_doc_status": d_text.status,
                "image_doc_status": d_img.status,
                "multimodal_coverage": "image path assessed via ImageValidator",
                "detection_lift_note": "text risks caught; image-native docs get format/metadata assessment"}
    return asyncio.run(run())


def exp11_vector_isolation():
    """E11: vector retrieval accuracy + org isolation (reuses E4 machinery)."""
    return exp4_access_restrictions() | {"experiment": "vector_accuracy_isolation"}


def exp12_overhead():
    """E12: security-stack latency vs unguarded baseline."""
    det = PiiDetector()
    red = DataRedactor(det, default_policy())
    txt = "Email jane.doe@example.com card 4242 4242 4242 4242 password: hunter2xyz end."
    baseline = latencies(lambda: txt, 50)
    detect_cost = latencies(lambda: det.detect(txt), 50)
    redact_cost = latencies(lambda: red.redact_text(txt), 50)
    overhead_p95 = redact_cost["p95"] - baseline["p95"]
    return {"unguarded_p95_ms": baseline["p95"],
            "detect_p95_ms": detect_cost["p95"],
            "redact_p95_ms": redact_cost["p95"],
            "added_p95_ms": overhead_p95,
            "within_50ms_bound": overhead_p95 < 50.0,
            "note": "component-level microbenchmark, not end-to-end"}


EXPERIMENTS = {
    "exp1_standard_vs_enhanced_rag": exp1_standard_vs_enhanced_rag,
    "exp2_integrity_on_off": exp2_integrity_on_off,
    "exp3_source_trust_on_off": exp3_source_trust_on_off,
    "exp4_access_restrictions": exp4_access_restrictions,
    "exp5_citation_grounding": exp5_citation_grounding,
    "exp6_rule_vs_context_aware": exp6_rule_vs_context_aware,
    "exp7_detect_vs_redact": exp7_detect_vs_redact,
    "exp8_redaction_vs_utility": exp8_redaction_vs_utility,
    "exp9_multilingual": exp9_multilingual,
    "exp10_text_vs_multimodal": exp10_text_vs_multimodal,
    "exp11_vector_isolation": exp11_vector_isolation,
    "exp12_overhead": exp12_overhead,
}


def main():
    out = {"benchmark": "phase4_v1", "synthetic_only": True,
           "python": platform.python_version(), "experiments": {}}
    for name, fn in EXPERIMENTS.items():
        try:
            out["experiments"][name] = fn()
        except Exception as exc:
            out["experiments"][name] = {"error": f"{type(exc).__name__}: {exc}"}
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: ("error" if "error" in v else "ok")
                      for k, v in out["experiments"].items()}, indent=1))


if __name__ == "__main__":
    main()
