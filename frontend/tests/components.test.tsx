import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import {
  Accordion,
  Button,
  Checkbox,
  CodeViewer,
  ConfirmationDialog,
  DataTable,
  DateRangeSelector,
  Dialog,
  DropdownMenu,
  EmptyState,
  ErrorState,
  Input,
  NotificationMessage,
  Pagination,
  RadioGroup,
  SearchField,
  SelectMenu,
  Switch,
  Tabs,
} from "../src/components/ui";
import {
  AuthorizationDecisionIndicator,
  ModelConfidenceIndicator,
  RiskScoreIndicator,
} from "../src/components/security/indicators";

afterEach(cleanup);

describe("SentinelAI X component library", () => {
  it("renders structured evidence as text without creating HTML elements from it", () => {
    const example = "<strong>synthetic evidence</strong>";
    const { container } = render(<CodeViewer code={example} language="text" />);
    assert.equal(container.querySelector("code")?.textContent, example);
    assert.equal(container.querySelector("code strong"), null);
  });

  it("announces loading and disabled button states and prevents activation", async () => {
    const user = userEvent.setup();
    let activated = false;
    const action = () => {
      activated = true;
    };
    render(
      <>
        <Button loading onClick={action}>
          Submitting
        </Button>
        <Button disabled onClick={action}>
          Disabled
        </Button>
      </>,
    );
    const loading = screen.getByRole("button", { name: "Submitting" });
    assert.equal((loading as HTMLButtonElement).disabled, true);
    assert.equal(loading.getAttribute("aria-busy"), "true");
    await user.click(screen.getByRole("button", { name: "Disabled" }));
    assert.equal(activated, false);
  });

  it("associates field errors and descriptions with inputs", () => {
    render(
      <Input
        label="API endpoint"
        description="Same-origin route only."
        error="Enter a valid route."
      />,
    );
    const input = screen.getByRole("textbox", { name: "API endpoint" });
    assert.equal(input.getAttribute("aria-invalid"), "true");
    assert.match(input.getAttribute("aria-describedby") ?? "", /description/);
    assert.match(input.getAttribute("aria-describedby") ?? "", /error/);
    assert.match(
      screen.getByRole("alert").textContent ?? "",
      /Enter a valid route/,
    );
  });

  it("keeps uncertainty explicit in security indicators", () => {
    render(
      <>
        <RiskScoreIndicator score={null} />
        <ModelConfidenceIndicator confidence={null} />
        <AuthorizationDecisionIndicator decision="unknown" />
      </>,
    );
    assert.ok(screen.getByText("Not assessed"));
    assert.ok(screen.getByText("Confidence unavailable"));
    assert.ok(screen.getByText("Decision unknown"));
  });

  it("fires a real sort action and exposes the active direction to assistive tech", async () => {
    const user = userEvent.setup();
    let received: unknown;
    const onSort = (next: unknown) => {
      received = next;
    };
    const rows = [{ id: "a", name: "Alpha" }];
    render(
      <DataTable
        caption="Agents"
        columns={[{ key: "name", header: "Name", sortable: true }]}
        rows={rows}
        getRowId={(row) => row.id}
        onSort={onSort}
      />,
    );
    await user.click(screen.getByRole("button", { name: /Name/ }));
    assert.deepEqual(received, { key: "name", direction: "asc" });
  });

  it("opens a labelled dialog from the keyboard-operable trigger", async () => {
    const user = userEvent.setup();
    render(
      <Dialog
        trigger={<Button>Open review</Button>}
        title="Review details"
        description="Summary for this record."
      >
        <p>Details</p>
      </Dialog>,
    );
    const trigger = screen.getByRole("button", { name: "Open review" });
    trigger.focus();
    await user.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog", { name: "Review details" });
    assert.ok(within(dialog).getByText("Summary for this record."));
    const close = within(dialog).getByRole("button", { name: "Close dialog" });
    await waitFor(() => assert.equal(document.activeElement, close));
    assert.equal(within(dialog).getAllByRole("button").length, 1);
    await user.keyboard("{Escape}");
    await waitFor(() => {
      assert.equal(screen.queryByRole("dialog"), null);
      assert.equal(document.activeElement, trigger);
    });
  });

  it("associates a single date range error with both invalid inputs", () => {
    render(
      <DateRangeSelector
        from="2026-12-10"
        to="2026-12-09"
        onChange={() => undefined}
      />,
    );
    const message = screen.getByRole("alert");
    assert.match(
      message.textContent ?? "",
      /Start date must be on or before end date/,
    );
    for (const label of ["From", "To"]) {
      const input = screen.getByLabelText(label);
      assert.equal(input.getAttribute("aria-invalid"), "true");
      assert.equal(input.getAttribute("aria-describedby"), message.id);
    }
  });

  it("supports accessible tabs and controlled search", async () => {
    const user = userEvent.setup();
    let changedTo = "";
    const onChange = (value: string) => {
      changedTo = value;
    };
    render(
      <>
        <Tabs
          defaultValue="one"
          tabs={[
            { value: "one", label: "One", content: <p>First panel</p> },
            { value: "two", label: "Two", content: <p>Second panel</p> },
          ]}
        />
        <SearchField value="" onChange={onChange} label="Filter events" />
      </>,
    );
    await user.click(screen.getByRole("tab", { name: "Two" }));
    assert.ok(screen.getByText("Second panel"));
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter events" }), {
      target: { value: "agent.started" },
    });
    assert.equal(changedTo, "agent.started");
  });

  it("updates checkbox, radio and switch state through their accessible roles", async () => {
    const user = userEvent.setup();
    let switchValue = false;
    let radioValue = "low";
    let checkboxValue = false;
    render(
      <>
        <Checkbox
          label="Include archived"
          onCheckedChange={(value) => {
            checkboxValue = value === true;
          }}
        />
        <RadioGroup
          label="Risk level"
          defaultValue="low"
          onValueChange={(value) => {
            radioValue = value;
          }}
          options={[
            { value: "low", label: "Low" },
            { value: "high", label: "High" },
          ]}
        />
        <Switch
          label="Enable stream"
          onCheckedChange={(value) => {
            switchValue = value;
          }}
        />
      </>,
    );
    await user.click(
      screen.getByRole("checkbox", { name: "Include archived" }),
    );
    await user.click(screen.getByRole("radio", { name: "High" }));
    await user.click(screen.getByRole("switch", { name: "Enable stream" }));
    assert.equal(checkboxValue, true);
    assert.equal(radioValue, "high");
    assert.equal(switchValue, true);
  });

  it("uses explicit empty and error feedback with an intentional retry action", async () => {
    const user = userEvent.setup();
    let retries = 0;
    render(
      <>
        <EmptyState
          title="No records"
          description="Nothing matched this view."
        />
        <ErrorState
          description="The service is unavailable."
          retry={() => {
            retries += 1;
          }}
        />
      </>,
    );
    assert.ok(screen.getByText("No records"));
    await user.click(screen.getByRole("button", { name: "Try again" }));
    assert.equal(retries, 1);
  });

  it("provides actionable pagination and dismissible notification feedback", async () => {
    const user = userEvent.setup();
    let nextOffset = -1;
    let dismissed = false;
    render(
      <>
        <Pagination
          offset={0}
          limit={5}
          hasMore
          onOffsetChange={(value) => {
            nextOffset = value;
          }}
        />
        <NotificationMessage
          title="Session notice"
          onDismiss={() => {
            dismissed = true;
          }}
        >
          A session expires soon.
        </NotificationMessage>
      </>,
    );
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await user.click(
      screen.getByRole("button", { name: "Dismiss Session notice" }),
    );
    assert.equal(nextOffset, 5);
    assert.equal(dismissed, true);
  });

  it("defaults buttons to non-submit and exposes select validation context", () => {
    render(
      <>
        <form>
          <Button>Safe form action</Button>
        </form>
        <SelectMenu
          label="Severity"
          value="high"
          onValueChange={() => undefined}
          options={[{ value: "high", label: "High" }]}
          description="Choose a severity."
          error="Selection is not permitted."
        />
      </>,
    );
    assert.equal(
      (
        screen.getByRole("button", {
          name: "Safe form action",
        }) as HTMLButtonElement
      ).type,
      "button",
    );
    const select = screen.getByRole("combobox", { name: "Severity" });
    assert.equal(select.getAttribute("aria-invalid"), "true");
    assert.match(select.getAttribute("aria-describedby") ?? "", /description/);
    assert.match(select.getAttribute("aria-describedby") ?? "", /error/);
  });

  it("associates switch descriptions with the control", () => {
    render(
      <Switch
        label="Enable event stream"
        description="Requires an available event service."
      />,
    );
    const control = screen.getByRole("switch", { name: "Enable event stream" });
    assert.match(control.getAttribute("aria-describedby") ?? "", /description/);
  });

  it("runs confirmation and menu actions only after the user selects them", async () => {
    const user = userEvent.setup();
    let confirmations = 0;
    let menuSelections = 0;
    render(
      <>
        <ConfirmationDialog
          trigger={<Button variant="danger">Revoke preview</Button>}
          title="Confirm revoke"
          description="This is only a component fixture."
          onConfirm={() => {
            confirmations += 1;
          }}
        />
        <DropdownMenu
          label="Record actions"
          trigger={<Button>Open record actions</Button>}
          items={[
            {
              label: "Copy reference",
              onSelect: () => {
                menuSelections += 1;
              },
            },
          ]}
        />
      </>,
    );

    await user.click(screen.getByRole("button", { name: "Revoke preview" }));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    assert.equal(confirmations, 1);

    await user.click(
      screen.getByRole("button", { name: "Open record actions" }),
    );
    await user.click(screen.getByRole("menuitem", { name: "Copy reference" }));
    assert.equal(menuSelections, 1);
  });

  it("supports keyboard-oriented accordion content and keeps progress bounded", async () => {
    const user = userEvent.setup();
    render(
      <>
        <Accordion
          items={[
            {
              value: "details",
              title: "Show details",
              content: <p>Accessible details</p>,
            },
          ]}
        />
        <Pagination
          offset={0}
          limit={0}
          hasMore
          onOffsetChange={(offset) => assert.equal(offset, 1)}
        />
      </>,
    );
    await user.click(screen.getByRole("button", { name: "Show details" }));
    assert.ok(screen.getByText("Accessible details"));
    await user.click(screen.getByRole("button", { name: "Next page" }));
  });
});
