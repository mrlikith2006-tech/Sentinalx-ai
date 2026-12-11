# Explainable AI frontend

The Gateway v1 contract exposes `POST /api/v1/explainability` with UUID
`decision_id` and `evidence_ref`. It requires `explainability.submit` and
returns an operation receipt. The Gateway can return 501 until the owner
service is connected. It provides no result lookup, polling, history,
version history, export, or organization-level metrics route. The frontend
shows the receipt separately and never uses an example in place of a result.

For integration, the result boundary is DeepSeek's
`DecisionExplanation.to_frontend()` schema and method 1.0.0. The frontend
view parser retains the documented explanation fields it needs and rejects
unknown versions or a changed advisory boundary. Only the documented Gateway
submission is wired. An authorized result and history contract must precede
live rendering. The in-process DeepSeek version store is bounded and does
not provide durable audit history.

Development preview is opt-in, visible only in development, and contains no
organization data. Generate it from the repository root with
`python -m frontend.scripts.generate-explanation-preview`. The generator
runs DeepSeek's attribution and explanation code for synthetic inputs and
copies selected measured fields from its committed research run. The demo
records and the measured research run are independent sources.

The waterfall displays the cumulative steps supplied by DeepSeek for the
evidence shown. The service may omit features or provide a non-additive
method. Confidence and coverage describe available evidence. Neither is a
calibrated probability of correctness. The dashboard visualizes statistical
associations and shows the returned method and limitations. Authorization
continues to use Gateway policy.
