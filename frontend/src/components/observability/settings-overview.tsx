"use client";

import {
  InfrastructureHealth,
  type MonitoringReferences,
} from "./infrastructure-health";
import { AccountSettings } from "@/components/settings/account-settings";
import { DisplayPreferencesForm } from "@/components/settings/display-preferences-form";
import { SettingsStatus } from "@/components/settings/settings-status";
import "@/components/settings/settings.css";

export function SettingsOverview(props: {
  references: MonitoringReferences;
  version: string;
  environment: string;
  twinConfigured: boolean;
}) {
  return (
    <div className="settings-stack">
      <header>
        <h1>Administration and settings</h1>
        <p>
          Manage browser display preferences and review verified account and
          service metadata.
        </p>
      </header>
      <nav
        className="settings-actions settings-links"
        aria-label="Settings sections"
      >
        <a href="#display-preferences">Display preferences</a>
        <a href="#account-settings">Profile and organization</a>
        <a href="#service-settings">Service configuration</a>
        <a href="#infrastructure-health">Infrastructure health</a>
      </nav>
      <DisplayPreferencesForm />
      <AccountSettings />
      <SettingsStatus {...props} />
      <InfrastructureHealth references={props.references} />
    </div>
  );
}
