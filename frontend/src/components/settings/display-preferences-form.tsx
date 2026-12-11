import { useEffect, useState, type FormEvent } from "react";
import {
  Button,
  Card,
  ConfirmationDialog,
  SelectField,
  StatusIndicator,
  type SelectOption,
} from "@/components/ui";
import {
  defaultDisplayPreferences,
  displayPreferencesSchema,
  type DisplayPreferences,
  type PreferenceSave,
} from "@/lib/preferences/display-preferences";
import { useAppStore } from "@/store/app-store";

type PreferenceKey = keyof DisplayPreferences;
const asOptions = (entries: [string, string][]): SelectOption[] =>
  entries.map(([value, label]) => ({ value, label }));
const groups: {
  title: string;
  description?: string;
  fields: {
    key: PreferenceKey;
    label: string;
    description?: string;
    options: SelectOption[];
  }[];
}[] = [
  {
    title: "Appearance",
    fields: [
      {
        key: "theme",
        label: "Theme",
        options: asOptions([
          ["system", "Follow system"],
          ["light", "Light"],
          ["dark", "Dark"],
        ]),
      },
      {
        key: "density",
        label: "Table row spacing",
        options: asOptions([
          ["comfortable", "Comfortable"],
          ["compact", "Compact"],
        ]),
      },
    ],
  },
  {
    title: "Accessibility",
    fields: [
      {
        key: "motion",
        label: "Reduced motion",
        description:
          "The application always respects your operating system’s reduced motion setting.",
        options: asOptions([
          ["system", "Follow system"],
          ["reduce", "Always reduce motion"],
        ]),
      },
    ],
  },
  {
    title: "Notifications",
    fields: [
      {
        key: "notifications",
        label: "Notification center display",
        description:
          "This changes the visible list and badge. Session and security notices keep their existing behavior.",
        options: asOptions([
          ["all", "Show all notices"],
          ["important", "Show warnings and errors"],
        ]),
      },
    ],
  },
  {
    title: "Dashboard",
    description:
      "Defaults apply to the main security dashboard. Its filters can be adjusted while working.",
    fields: [
      {
        key: "refreshMs",
        label: "Default refresh frequency",
        options: asOptions([
          ["0", "Manual refresh"],
          ["30000", "Every 30 seconds"],
          ["60000", "Every minute"],
          ["300000", "Every 5 minutes"],
        ]),
      },
      {
        key: "dateRange",
        label: "Default date range (UTC)",
        options: asOptions([
          ["all", "All returned dates"],
          ["7d", "Last 7 calendar days"],
          ["30d", "Last 30 calendar days"],
          ["90d", "Last 90 calendar days"],
        ]),
      },
    ],
  },
  {
    title: "Research",
    fields: [
      {
        key: "researchView",
        label: "Research Laboratory starting view",
        description:
          "Choose the initial status filter for the experiment inventory.",
        options: asOptions([
          ["all", "All entries"],
          ["completed", "Completed experiments"],
        ]),
      },
    ],
  },
];

function useUnsavedWarning(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const unload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const linkClick = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      )
        return;
      const link =
        event.target instanceof Element
          ? event.target.closest<HTMLAnchorElement>("a[href]")
          : null;
      if (
        !link ||
        link.hasAttribute("download") ||
        (link.target && link.target !== "_self")
      )
        return;
      const destination = new URL(link.href, window.location.href);
      if (
        destination.origin !== window.location.origin ||
        (destination.pathname === window.location.pathname &&
          destination.search === window.location.search)
      )
        return;
      if (
        !window.confirm(
          "Leave Settings and discard your unsaved display preferences?",
        )
      ) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", unload);
    document.addEventListener("click", linkClick, true);
    return () => {
      window.removeEventListener("beforeunload", unload);
      document.removeEventListener("click", linkClick, true);
    };
  }, [dirty]);
}

export function DisplayPreferencesForm() {
  const saved = useAppStore((state) => state.displayPreferences);
  const ready = useAppStore((state) => state.preferencesReady);
  const save = useAppStore((state) => state.saveDisplayPreferences);
  const [draft, setDraft] = useState<Partial<Record<PreferenceKey, string>>>(
    {},
  );
  const [errors, setErrors] = useState<Partial<Record<PreferenceKey, string>>>(
    {},
  );
  const [feedback, setFeedback] = useState<{
    text: string;
    warning?: boolean;
  }>();
  const dirty = Object.entries(draft).some(
    ([key, value]) => String(saved[key as PreferenceKey]) !== value,
  );
  useUnsavedWarning(dirty);

  function update(key: PreferenceKey, value: string) {
    setDraft((current) => {
      const next = { ...current };
      if (String(saved[key]) === value) delete next[key];
      else next[key] = value;
      return next;
    });
    setErrors((current) => ({ ...current, [key]: undefined }));
    setFeedback(undefined);
  }

  function reportSave(result: PreferenceSave, reset: boolean) {
    if (result === "invalid") {
      setFeedback({
        text: "Choose supported values before saving.",
        warning: true,
      });
      return;
    }
    setDraft({});
    setErrors({});
    setFeedback(
      result === "memory"
        ? {
            text: `${reset ? "Defaults applied" : "Preferences applied"} for this tab. Browser storage is unavailable.`,
            warning: true,
          }
        : {
            text: reset
              ? "Default display preferences restored."
              : "Display preferences saved in this browser.",
          },
    );
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!dirty || !ready) return;
    const result = displayPreferencesSchema.safeParse({
      ...saved,
      ...draft,
      refreshMs:
        draft.refreshMs === undefined
          ? saved.refreshMs
          : draft.refreshMs
            ? Number(draft.refreshMs)
            : NaN,
    });
    if (!result.success) {
      setErrors(
        Object.fromEntries(
          result.error.issues.map((issue) => [
            issue.path[0],
            "Choose a supported option.",
          ]),
        ),
      );
      setFeedback({
        text: "Review the highlighted preference fields.",
        warning: true,
      });
      return;
    }
    reportSave(save(result.data), false);
  }

  return (
    <section
      className="settings-stack"
      id="display-preferences"
      aria-labelledby="display-heading"
    >
      <header>
        <h2 id="display-heading">Display preferences</h2>
        <p>
          These choices are local to this browser and apply across
          organizations.
        </p>
      </header>
      <form className="settings-stack" onSubmit={submit}>
        <fieldset className="settings-preference-fields" disabled={!ready}>
          <legend className="sr-only">Browser display preferences</legend>
          {groups.map((group) => (
            <Card
              key={group.title}
              title={group.title}
              description={group.description}
            >
              <div className="settings-grid">
                {group.fields.map((field) => (
                  <SelectField
                    key={field.key}
                    label={field.label}
                    description={field.description}
                    error={errors[field.key]}
                    value={draft[field.key] ?? String(saved[field.key])}
                    options={field.options}
                    onChange={(event) => update(field.key, event.target.value)}
                  />
                ))}
              </div>
            </Card>
          ))}
        </fieldset>
        <div className="settings-save">
          <div className="settings-actions">
            <Button type="submit" disabled={!ready || !dirty}>
              Save preferences
            </Button>
            <Button
              variant="secondary"
              disabled={!dirty}
              onClick={() => {
                setDraft({});
                setErrors({});
                setFeedback({ text: "Unsaved changes discarded." });
              }}
            >
              Cancel edits
            </Button>
            <ConfirmationDialog
              title="Restore default display preferences?"
              description="Saved browser display preferences will return to their defaults. Any unsaved edits will be discarded."
              confirmLabel="Restore defaults"
              onConfirm={() =>
                reportSave(save(defaultDisplayPreferences, true), true)
              }
              trigger={
                <Button variant="ghost" disabled={!ready}>
                  Reset preferences
                </Button>
              }
            />
          </div>
          <div role="status" aria-live="polite">
            {dirty && (
              <StatusIndicator label="Unsaved changes" tone="warning" />
            )}
            {feedback && (
              <p className={feedback.warning ? "settings-warning" : undefined}>
                {feedback.text}
              </p>
            )}
          </div>
        </div>
      </form>
    </section>
  );
}
