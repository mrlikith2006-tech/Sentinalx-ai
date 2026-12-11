"use client";

import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
} from "react";
import {
  Accordion as AccordionPrimitive,
  AlertDialog,
  Checkbox as CheckboxPrimitive,
  Dialog as DialogPrimitive,
  DropdownMenu as DropdownPrimitive,
  Popover as PopoverPrimitive,
  Progress as ProgressPrimitive,
  RadioGroup as RadioPrimitive,
  Select as SelectPrimitive,
  Switch as SwitchPrimitive,
  Tabs as TabsPrimitive,
  Tooltip as TooltipPrimitive,
} from "radix-ui";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Info,
  LoaderCircle,
  Search,
  X,
} from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";
export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  ref?: Ref<HTMLButtonElement>;
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leadingIcon?: ReactNode;
  trailingIcon?: ReactNode;
}

export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  loading = false,
  leadingIcon,
  trailingIcon,
  className = "",
  children,
  disabled,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`sx-button sx-button-${variant} sx-button-${size} ${className}`.trim()}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading ? (
        <LoaderCircle className="sx-spinner" size={16} aria-hidden="true" />
      ) : (
        leadingIcon
      )}
      <span>{children}</span>
      {!loading && trailingIcon}
    </button>
  );
}

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  description?: string;
  error?: string;
  leadingIcon?: ReactNode;
}

export function Input({
  id,
  label,
  description,
  error,
  leadingIcon,
  className = "",
  "aria-describedby": describedBy,
  "aria-invalid": invalid,
  ...props
}: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const descriptionId = description ? `${inputId}-description` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  return (
    <div className="sx-field">
      {label && (
        <label className="sx-label" htmlFor={inputId}>
          {label}
          {props.required && (
            <span aria-hidden="true" className="sx-required">
              {" "}
              *
            </span>
          )}
        </label>
      )}
      <div
        className={`sx-input-wrap ${error || invalid === true ? "is-invalid" : ""}`}
      >
        {leadingIcon && (
          <span className="sx-input-icon" aria-hidden="true">
            {leadingIcon}
          </span>
        )}
        <input
          id={inputId}
          className={`sx-input ${leadingIcon ? "has-leading-icon" : ""} ${className}`.trim()}
          aria-invalid={error ? true : invalid}
          aria-describedby={
            [describedBy, descriptionId, errorId].filter(Boolean).join(" ") ||
            undefined
          }
          {...props}
        />
      </div>
      {description && (
        <p className="sx-help" id={descriptionId}>
          {description}
        </p>
      )}
      {error && (
        <p className="sx-error" id={errorId} role="alert">
          <AlertCircle size={14} aria-hidden="true" />
          {error}
        </p>
      )}
    </div>
  );
}

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}
export interface SelectFieldProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  description?: string;
  error?: string;
  options: readonly SelectOption[];
  placeholder?: string;
}

/** Native select preserves familiar keyboard behavior and works without client-side widgets. */
export function SelectField({
  id,
  label,
  description,
  error,
  options,
  placeholder = "Select an option",
  className = "",
  ...props
}: SelectFieldProps) {
  const generatedId = useId();
  const selectId = id ?? generatedId;
  const descriptionId = description ? `${selectId}-description` : undefined;
  const errorId = error ? `${selectId}-error` : undefined;
  return (
    <div className="sx-field">
      {label && (
        <label className="sx-label" htmlFor={selectId}>
          {label}
        </label>
      )}
      <div className={`sx-select-wrap ${error ? "is-invalid" : ""}`}>
        <select
          id={selectId}
          className={`sx-select ${className}`.trim()}
          aria-invalid={Boolean(error)}
          aria-describedby={
            [descriptionId, errorId].filter(Boolean).join(" ") || undefined
          }
          {...props}
        >
          <option value="" disabled>
            {placeholder}
          </option>
          {options.map((option) => (
            <option
              value={option.value}
              disabled={option.disabled}
              key={option.value}
            >
              {option.label}
            </option>
          ))}
        </select>
        <ChevronDown size={16} aria-hidden="true" />
      </div>
      {description && (
        <p className="sx-help" id={descriptionId}>
          {description}
        </p>
      )}
      {error && (
        <p className="sx-error" id={errorId} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function SelectMenu({
  value,
  onValueChange,
  label,
  options,
  placeholder = "Select an option",
  disabled = false,
  description,
  error,
}: {
  value?: string;
  onValueChange(value: string): void;
  label: string;
  options: readonly SelectOption[];
  placeholder?: string;
  disabled?: boolean;
  description?: string;
  error?: string;
}) {
  const id = useId();
  const descriptionId = description ? `${id}-description` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  return (
    <div className="sx-field">
      <span className="sx-label" id={id}>
        {label}
      </span>
      <SelectPrimitive.Root
        value={value}
        onValueChange={onValueChange}
        disabled={disabled}
      >
        <SelectPrimitive.Trigger
          className={`sx-select-trigger ${error ? "is-invalid" : ""}`}
          aria-labelledby={id}
          aria-invalid={Boolean(error)}
          aria-describedby={
            [descriptionId, errorId].filter(Boolean).join(" ") || undefined
          }
        >
          <SelectPrimitive.Value placeholder={placeholder} />
          <SelectPrimitive.Icon>
            <ChevronDown size={16} aria-hidden="true" />
          </SelectPrimitive.Icon>
        </SelectPrimitive.Trigger>
        <SelectPrimitive.Portal>
          <SelectPrimitive.Content
            className="sx-select-content"
            position="popper"
          >
            <SelectPrimitive.Viewport>
              {options.map((option) => (
                <SelectPrimitive.Item
                  className="sx-select-item"
                  value={option.value}
                  disabled={option.disabled}
                  key={option.value}
                >
                  <SelectPrimitive.ItemText>
                    {option.label}
                  </SelectPrimitive.ItemText>
                  <SelectPrimitive.ItemIndicator>
                    <Check size={14} />
                  </SelectPrimitive.ItemIndicator>
                </SelectPrimitive.Item>
              ))}
            </SelectPrimitive.Viewport>
          </SelectPrimitive.Content>
        </SelectPrimitive.Portal>
      </SelectPrimitive.Root>
      {description && (
        <p className="sx-help" id={descriptionId}>
          {description}
        </p>
      )}
      {error && (
        <p className="sx-error" id={errorId} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function Checkbox({
  label,
  description,
  checked,
  defaultChecked,
  onCheckedChange,
  disabled = false,
  name,
  value,
}: {
  label: string;
  description?: string;
  checked?: boolean | "indeterminate";
  defaultChecked?: boolean;
  onCheckedChange?(checked: boolean | "indeterminate"): void;
  disabled?: boolean;
  name?: string;
  value?: string;
}) {
  const id = useId();
  return (
    <div className={`sx-check-row ${disabled ? "is-disabled" : ""}`}>
      <CheckboxPrimitive.Root
        id={id}
        className="sx-checkbox"
        checked={checked}
        defaultChecked={defaultChecked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        name={name}
        value={value}
        aria-describedby={description ? `${id}-description` : undefined}
      >
        <CheckboxPrimitive.Indicator>
          <Check size={13} strokeWidth={3} />
        </CheckboxPrimitive.Indicator>
      </CheckboxPrimitive.Root>
      <div>
        <label htmlFor={id} className="sx-check-label">
          {label}
        </label>
        {description && (
          <p className="sx-help" id={`${id}-description`}>
            {description}
          </p>
        )}
      </div>
    </div>
  );
}

export interface RadioOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
}
export function RadioGroup({
  label,
  name,
  value,
  defaultValue,
  onValueChange,
  options,
  orientation = "vertical",
}: {
  label: string;
  name?: string;
  value?: string;
  defaultValue?: string;
  onValueChange?(value: string): void;
  options: readonly RadioOption[];
  orientation?: "horizontal" | "vertical";
}) {
  const id = useId();
  return (
    <fieldset className="sx-fieldset">
      <legend className="sx-label">{label}</legend>
      <RadioPrimitive.Root
        className={`sx-radio-group sx-radio-${orientation}`}
        name={name}
        value={value}
        defaultValue={defaultValue}
        onValueChange={onValueChange}
        aria-labelledby={id}
      >
        <span className="sr-only" id={id}>
          {label}
        </span>
        {options.map((option) => (
          <div
            className={`sx-radio-row ${option.disabled ? "is-disabled" : ""}`}
            key={option.value}
          >
            <RadioPrimitive.Item
              id={`${id}-${option.value}`}
              value={option.value}
              disabled={option.disabled}
              className="sx-radio"
            >
              <RadioPrimitive.Indicator />
            </RadioPrimitive.Item>
            <div>
              <label
                className="sx-check-label"
                htmlFor={`${id}-${option.value}`}
              >
                {option.label}
              </label>
              {option.description && (
                <p className="sx-help">{option.description}</p>
              )}
            </div>
          </div>
        ))}
      </RadioPrimitive.Root>
    </fieldset>
  );
}

export function Switch({
  label,
  checked,
  defaultChecked,
  onCheckedChange,
  disabled = false,
  description,
}: {
  label: string;
  checked?: boolean;
  defaultChecked?: boolean;
  onCheckedChange?(checked: boolean): void;
  disabled?: boolean;
  description?: string;
}) {
  const id = useId();
  return (
    <div className={`sx-switch-row ${disabled ? "is-disabled" : ""}`}>
      <div>
        <label className="sx-check-label" htmlFor={id}>
          {label}
        </label>
        {description && (
          <p className="sx-help" id={`${id}-description`}>
            {description}
          </p>
        )}
      </div>
      <SwitchPrimitive.Root
        id={id}
        className="sx-switch"
        checked={checked}
        defaultChecked={defaultChecked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-describedby={description ? `${id}-description` : undefined}
      >
        <SwitchPrimitive.Thumb className="sx-switch-thumb" />
      </SwitchPrimitive.Root>
    </div>
  );
}

export function Dialog({
  trigger,
  title,
  description,
  children,
  open,
  onOpenChange,
  onOpenAutoFocus,
  onCloseAutoFocus,
  footer,
  className = "",
}: {
  trigger?: ReactNode;
  title: string;
  description?: string;
  children: ReactNode;
  open?: boolean;
  onOpenChange?(open: boolean): void;
  onOpenAutoFocus?(event: Event): void;
  onCloseAutoFocus?(event: Event): void;
  footer?: ReactNode;
  className?: string;
}) {
  const opener = useRef<HTMLElement | null>(null);
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      {trigger && (
        <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger>
      )}
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="sx-overlay" />
        <DialogPrimitive.Content
          className={`sx-dialog ${className}`}
          {...(!description && { "aria-describedby": undefined })}
          onOpenAutoFocus={(event) => {
            opener.current =
              document.activeElement instanceof HTMLElement
                ? document.activeElement
                : null;
            onOpenAutoFocus?.(event);
          }}
          onCloseAutoFocus={(event) => {
            onCloseAutoFocus?.(event);
            if (
              !event.defaultPrevented &&
              !trigger &&
              opener.current?.isConnected
            ) {
              event.preventDefault();
              opener.current.focus();
            }
          }}
        >
          <div className="sx-dialog-heading">
            <div>
              <DialogPrimitive.Title className="sx-dialog-title">
                {title}
              </DialogPrimitive.Title>
              {description && (
                <DialogPrimitive.Description className="sx-dialog-description">
                  {description}
                </DialogPrimitive.Description>
              )}
            </div>
            <DialogPrimitive.Close
              className="sx-icon-button"
              aria-label="Close dialog"
            >
              <X size={17} aria-hidden="true" />
            </DialogPrimitive.Close>
          </div>
          <div className="sx-dialog-body">{children}</div>
          {footer && <div className="sx-dialog-footer">{footer}</div>}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export function Drawer(props: Parameters<typeof Dialog>[0]) {
  return <Dialog {...props} className={`sx-drawer ${props.className ?? ""}`} />;
}

export function ConfirmationDialog({
  trigger,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  destructive = false,
  onConfirm,
  open,
  onOpenChange,
}: {
  trigger?: ReactNode;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
  onConfirm(): void;
  open?: boolean;
  onOpenChange?(open: boolean): void;
}) {
  return (
    <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
      {trigger && <AlertDialog.Trigger asChild>{trigger}</AlertDialog.Trigger>}
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="sx-overlay" />
        <AlertDialog.Content className="sx-dialog sx-confirm-dialog">
          <AlertDialog.Title className="sx-dialog-title">
            {title}
          </AlertDialog.Title>
          <AlertDialog.Description className="sx-dialog-description">
            {description}
          </AlertDialog.Description>
          <div className="sx-dialog-footer">
            <AlertDialog.Cancel asChild>
              <Button variant="secondary">{cancelLabel}</Button>
            </AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <Button
                variant={destructive ? "danger" : "primary"}
                onClick={onConfirm}
              >
                {confirmLabel}
              </Button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}

export function Tooltip({
  content,
  children,
  side = "top",
}: {
  content: string;
  children: ReactNode;
  side?: "top" | "right" | "bottom" | "left";
}) {
  return (
    <TooltipPrimitive.Provider delayDuration={250}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content
            className="sx-tooltip"
            side={side}
            sideOffset={6}
          >
            {content}
            <TooltipPrimitive.Arrow className="sx-tooltip-arrow" />
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  );
}

export function Popover({
  trigger,
  label,
  children,
  align = "start",
  open,
  onOpenChange,
}: {
  trigger: ReactNode;
  label: string;
  children: ReactNode;
  align?: "start" | "center" | "end";
  open?: boolean;
  onOpenChange?(open: boolean): void;
}) {
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <PopoverPrimitive.Trigger asChild>{trigger}</PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          className="sx-popover"
          aria-label={label}
          align={align}
          collisionPadding={12}
          sideOffset={6}
        >
          {children}
          <PopoverPrimitive.Arrow className="sx-popover-arrow" />
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

export function DropdownMenu({
  trigger,
  items,
  label,
}: {
  trigger: ReactNode;
  label: string;
  items: readonly {
    label: string;
    onSelect(): void;
    disabled?: boolean;
    destructive?: boolean;
    shortcut?: string;
  }[];
}) {
  return (
    <DropdownPrimitive.Root>
      <DropdownPrimitive.Trigger asChild>{trigger}</DropdownPrimitive.Trigger>
      <DropdownPrimitive.Portal>
        <DropdownPrimitive.Content
          className="sx-menu"
          align="end"
          sideOffset={5}
          aria-label={label}
        >
          {items.map((item) => (
            <DropdownPrimitive.Item
              key={item.label}
              className={`sx-menu-item ${item.destructive ? "is-destructive" : ""}`}
              onSelect={item.onSelect}
              disabled={item.disabled}
            >
              {item.label}
              {item.shortcut && (
                <span className="sx-shortcut">{item.shortcut}</span>
              )}
            </DropdownPrimitive.Item>
          ))}
        </DropdownPrimitive.Content>
      </DropdownPrimitive.Portal>
    </DropdownPrimitive.Root>
  );
}

export function Tabs({
  value,
  onValueChange,
  defaultValue,
  tabs,
}: {
  value?: string;
  onValueChange?(value: string): void;
  defaultValue?: string;
  tabs: readonly {
    value: string;
    label: string;
    content: ReactNode;
    disabled?: boolean;
  }[];
}) {
  return (
    <TabsPrimitive.Root
      className="sx-tabs"
      value={value}
      onValueChange={onValueChange}
      defaultValue={defaultValue}
    >
      <TabsPrimitive.List className="sx-tab-list" aria-label="Sections">
        {tabs.map((tab) => (
          <TabsPrimitive.Trigger
            key={tab.value}
            value={tab.value}
            disabled={tab.disabled}
            className="sx-tab-trigger"
          >
            {tab.label}
          </TabsPrimitive.Trigger>
        ))}
      </TabsPrimitive.List>
      {tabs.map((tab) => (
        <TabsPrimitive.Content
          className="sx-tab-content"
          key={tab.value}
          value={tab.value}
        >
          {tab.content}
        </TabsPrimitive.Content>
      ))}
    </TabsPrimitive.Root>
  );
}

export function Accordion({
  items,
  type = "single",
}: {
  items: readonly { value: string; title: string; content: ReactNode }[];
  type?: "single" | "multiple";
}) {
  return (
    <AccordionPrimitive.Root className="sx-accordion" type={type} collapsible>
      {items.map((item) => (
        <AccordionPrimitive.Item
          className="sx-accordion-item"
          value={item.value}
          key={item.value}
        >
          <AccordionPrimitive.Header>
            <AccordionPrimitive.Trigger className="sx-accordion-trigger">
              {item.title}
              <ChevronDown size={16} aria-hidden="true" />
            </AccordionPrimitive.Trigger>
          </AccordionPrimitive.Header>
          <AccordionPrimitive.Content className="sx-accordion-content">
            {item.content}
          </AccordionPrimitive.Content>
        </AccordionPrimitive.Item>
      ))}
    </AccordionPrimitive.Root>
  );
}

export function Card({
  title,
  headingLevel = 2,
  description,
  action,
  children,
  className = "",
}: {
  title?: string;
  headingLevel?: 2 | 3 | 4;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const Heading = `h${headingLevel}` as const;
  return (
    <section className={`sx-card ${className}`.trim()}>
      {(title || description || action) && (
        <header className="sx-card-header">
          <div>
            {title && <Heading className="sx-card-title">{title}</Heading>}
            {description && (
              <p className="sx-card-description">{description}</p>
            )}
          </div>
          {action}
        </header>
      )}
      <div className="sx-card-content">{children}</div>
    </section>
  );
}

export function MetricCard({
  label,
  value,
  detail,
  trend,
  icon,
}: {
  label: string;
  value: ReactNode;
  detail?: string;
  trend?: { direction: "up" | "down" | "neutral"; label: string };
  icon?: ReactNode;
}) {
  return (
    <article className="sx-metric-card">
      <div className="sx-metric-head">
        <span>{label}</span>
        {icon && (
          <span className="sx-metric-icon" aria-hidden="true">
            {icon}
          </span>
        )}
      </div>
      <strong className="sx-metric-value">{value}</strong>
      <div className="sx-metric-foot">
        {trend && (
          <span className={`sx-metric-trend sx-trend-${trend.direction}`}>
            {trend.label}
          </span>
        )}
        {detail && <span>{detail}</span>}
      </div>
    </article>
  );
}

export function ScrollableRegion({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  const region = useRef<HTMLDivElement>(null);
  const [overflowing, setOverflowing] = useState(false);
  useEffect(() => {
    const element = region.current;
    if (!element) return;
    const measure = () =>
      setOverflowing(
        element.scrollWidth > element.clientWidth ||
          element.scrollHeight > element.clientHeight,
      );
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    return () => observer.disconnect();
  }, [children]);
  return (
    <div
      ref={region}
      className={className}
      role={overflowing ? "region" : undefined}
      aria-label={overflowing ? label : undefined}
      tabIndex={overflowing ? 0 : undefined}
    >
      {children}
    </div>
  );
}

export interface DataColumn<T> {
  key: keyof T | string;
  header: string;
  render?(row: T): ReactNode;
  align?: "left" | "center" | "right";
  sortable?: boolean;
}
export function DataTable<T>({
  columns,
  rows,
  getRowId,
  caption,
  empty,
  className = "",
  sort,
  onSort,
}: {
  columns: readonly DataColumn<T>[];
  rows: readonly T[];
  getRowId(row: T): string;
  caption: string;
  empty?: ReactNode;
  className?: string;
  sort?: { key: string; direction: "asc" | "desc" };
  onSort?(next: { key: string; direction: "asc" | "desc" }): void;
}) {
  return (
    <ScrollableRegion
      label={caption}
      className={`sx-table-scroll ${className}`}
    >
      <table className="sx-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((column) => {
              const key = String(column.key);
              const activeDirection =
                sort?.key === key ? sort.direction : undefined;
              return (
                <th
                  key={key}
                  scope="col"
                  aria-sort={
                    activeDirection
                      ? activeDirection === "asc"
                        ? "ascending"
                        : "descending"
                      : undefined
                  }
                  className={`text-${column.align ?? "left"}`}
                >
                  {column.sortable && onSort ? (
                    <button
                      type="button"
                      className="sx-sort-button"
                      onClick={() =>
                        onSort({
                          key,
                          direction: activeDirection === "asc" ? "desc" : "asc",
                        })
                      }
                    >
                      {column.header}
                      {activeDirection === "asc" ? (
                        <ArrowUp size={13} aria-hidden="true" />
                      ) : activeDirection === "desc" ? (
                        <ArrowDown size={13} aria-hidden="true" />
                      ) : (
                        <ArrowUpDown size={13} aria-hidden="true" />
                      )}
                    </button>
                  ) : (
                    column.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            rows.map((row) => (
              <tr key={getRowId(row)}>
                {columns.map((column) => (
                  <td
                    key={String(column.key)}
                    className={`text-${column.align ?? "left"}`}
                  >
                    {column.render
                      ? column.render(row)
                      : String(
                          (row as Record<string, unknown>)[
                            String(column.key)
                          ] ?? "—",
                        )}
                  </td>
                ))}
              </tr>
            ))
          ) : (
            <tr>
              <td colSpan={columns.length}>
                <div className="sx-table-empty">
                  {empty ?? "No records match the current view."}
                </div>
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </ScrollableRegion>
  );
}

export function Pagination({
  offset,
  limit,
  hasMore,
  onOffsetChange,
  label = "Results",
}: {
  offset: number;
  limit: number;
  hasMore: boolean;
  onOffsetChange(offset: number): void;
  label?: string;
}) {
  const safeLimit = Number.isFinite(limit) ? Math.max(1, Math.trunc(limit)) : 1;
  const safeOffset = Number.isFinite(offset)
    ? Math.max(0, Math.trunc(offset))
    : 0;
  const currentPage = Math.floor(safeOffset / safeLimit) + 1;
  return (
    <nav className="sx-pagination" aria-label={`${label} pagination`}>
      <span className="sx-page-label">
        Page <strong>{currentPage}</strong>
      </span>
      <div>
        <Button
          variant="secondary"
          size="sm"
          aria-label="Previous page"
          disabled={safeOffset <= 0}
          leadingIcon={<ChevronLeft size={15} />}
          onClick={() => onOffsetChange(Math.max(0, safeOffset - safeLimit))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          size="sm"
          aria-label="Next page"
          disabled={!hasMore}
          trailingIcon={<ChevronRight size={15} />}
          onClick={() => onOffsetChange(safeOffset + safeLimit)}
        >
          Next
        </Button>
      </div>
    </nav>
  );
}

export function SearchField({
  value,
  onChange,
  label = "Search",
  placeholder = "Search records",
  className = "",
}: {
  value: string;
  onChange(value: string): void;
  label?: string;
  placeholder?: string;
  className?: string;
}) {
  const id = useId();
  return (
    <div className={`sx-search ${className}`}>
      <label className="sr-only" htmlFor={id}>
        {label}
      </label>
      <Search size={16} aria-hidden="true" />
      <input
        id={id}
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
      />
      <span aria-live="polite" className="sr-only">
        {value ? `Filtering by ${value}` : "Search cleared"}
      </span>
    </div>
  );
}

export function FilterPanel({
  title = "Filters",
  children,
  onApply,
  onReset,
  applyLabel = "Apply filters",
  resetLabel = "Reset",
}: {
  title?: string;
  children: ReactNode;
  onApply(): void;
  onReset(): void;
  applyLabel?: string;
  resetLabel?: string;
}) {
  return (
    <form
      className="sx-filter-panel"
      onSubmit={(event) => {
        event.preventDefault();
        onApply();
      }}
    >
      <div className="sx-filter-title">
        <h3>{title}</h3>
        <button type="button" className="sx-link-button" onClick={onReset}>
          {resetLabel}
        </button>
      </div>
      <div className="sx-filter-fields">{children}</div>
      <Button type="submit" size="sm">
        {applyLabel}
      </Button>
    </form>
  );
}

export function DateRangeSelector({
  from,
  to,
  onChange,
  label = "Date range",
  error,
}: {
  from: string;
  to: string;
  onChange(range: { from: string; to: string }): void;
  label?: string;
  error?: string;
}) {
  const id = useId();
  const message =
    error ||
    (from && to && from > to
      ? "Start date must be on or before end date."
      : undefined);
  const validation = {
    "aria-invalid": message ? true : undefined,
    "aria-describedby": message ? id : undefined,
  };
  return (
    <fieldset className="sx-date-range">
      <legend className="sx-label">{label}</legend>
      <div>
        <Input
          label="From"
          type="date"
          value={from}
          max={to || undefined}
          {...validation}
          onChange={(event) => onChange({ from: event.target.value, to })}
        />
        <Input
          label="To"
          type="date"
          value={to}
          min={from || undefined}
          {...validation}
          onChange={(event) => onChange({ from, to: event.target.value })}
        />
      </div>
      {message && (
        <p className="sx-error" id={id} role="alert">
          {message}
        </p>
      )}
    </fieldset>
  );
}

export type StatusTone =
  | "success"
  | "warning"
  | "critical"
  | "info"
  | "unknown"
  | "neutral"
  | "synthetic";
export function StatusIndicator({
  label,
  tone = "neutral",
  icon,
}: {
  label: string;
  tone?: StatusTone;
  icon?: ReactNode;
}) {
  return (
    <span className={`sx-status sx-status-${tone}`}>
      <span className="sx-status-symbol" aria-hidden="true">
        {icon ?? <i />}
      </span>
      <span>{label}</span>
    </span>
  );
}

export type Severity =
  "critical" | "high" | "medium" | "low" | "informational" | "unknown";
const severityTone: Record<Severity, StatusTone> = {
  critical: "critical",
  high: "critical",
  medium: "warning",
  low: "info",
  informational: "neutral",
  unknown: "unknown",
};
export function SeverityIndicator({ severity }: { severity: Severity }) {
  const label =
    severity === "unknown"
      ? "Severity unknown"
      : `${severity.charAt(0).toUpperCase()}${severity.slice(1)} severity`;
  return <StatusIndicator label={label} tone={severityTone[severity]} />;
}

export function ProgressIndicator({
  value,
  max = 100,
  label,
  indeterminate = false,
}: {
  value?: number;
  max?: number;
  label: string;
  indeterminate?: boolean;
}) {
  const safeMax = Number.isFinite(max) && max > 0 ? max : 100;
  const normalized =
    value === undefined || !Number.isFinite(value)
      ? undefined
      : Math.max(0, Math.min(safeMax, value));
  const isIndeterminate = indeterminate || normalized === undefined;
  return (
    <div className="sx-progress-wrap">
      <div className="sx-progress-label">
        <span>{label}</span>
        {!isIndeterminate && normalized !== undefined && (
          <span>{Math.round((normalized / safeMax) * 100)}%</span>
        )}
      </div>
      <ProgressPrimitive.Root
        className="sx-progress"
        value={isIndeterminate ? undefined : normalized}
        max={safeMax}
        aria-label={label}
      >
        <ProgressPrimitive.Indicator
          className={`sx-progress-indicator ${isIndeterminate ? "is-indeterminate" : ""}`}
          style={
            normalized === undefined || isIndeterminate
              ? undefined
              : {
                  transform: `translateX(-${100 - (normalized / safeMax) * 100}%)`,
                }
          }
        />
      </ProgressPrimitive.Root>
    </div>
  );
}

export function LoadingSkeleton({
  lines = 3,
  className = "",
}: {
  lines?: number;
  className?: string;
}) {
  return (
    <div
      className={`sx-skeleton-group ${className}`}
      role="status"
      aria-label="Loading content"
    >
      {Array.from({ length: Math.max(1, lines) }, (_, index) => (
        <span className="sx-skeleton" key={index} />
      ))}
      <span className="sr-only">Loading</span>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="sx-state sx-empty" role="status">
      <span className="sx-state-icon" aria-hidden="true">
        <Info size={19} />
      </span>
      <h3>{title}</h3>
      <p>{description}</p>
      {action && <div className="sx-state-action">{action}</div>}
    </div>
  );
}

export function ErrorState({
  title = "Unable to load this view",
  description,
  retry,
  requestId,
}: {
  title?: string;
  description: string;
  retry?: () => void;
  requestId?: string;
}) {
  return (
    <div className="sx-state sx-error-state" role="alert">
      <span className="sx-state-icon" aria-hidden="true">
        <AlertCircle size={19} />
      </span>
      <h3>{title}</h3>
      <p>{description}</p>
      {requestId && <code>Request ID: {requestId}</code>}
      {retry && (
        <Button variant="secondary" size="sm" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function NotificationMessage({
  title,
  children,
  tone = "info",
  onDismiss,
}: {
  title: string;
  children: ReactNode;
  tone?: "info" | "success" | "warning" | "critical";
  onDismiss?(): void;
}) {
  return (
    <div
      className={`sx-notification sx-notification-${tone}`}
      role={tone === "critical" ? "alert" : "status"}
    >
      <span className="sx-notification-mark" aria-hidden="true">
        {tone === "success" ? (
          <Check size={17} />
        ) : tone === "critical" ? (
          <AlertCircle size={17} />
        ) : (
          <Info size={17} />
        )}
      </span>
      <div>
        <strong>{title}</strong>
        <div>{children}</div>
      </div>
      {onDismiss && (
        <button
          type="button"
          className="sx-icon-button"
          aria-label={`Dismiss ${title}`}
          onClick={onDismiss}
        >
          <X size={16} />
        </button>
      )}
    </div>
  );
}

export function Timeline({
  items,
  label = "Activity timeline",
}: {
  items: readonly {
    id: string;
    title: string;
    description?: string;
    timestamp: string;
    tone?: StatusTone;
  }[];
  label?: string;
}) {
  return (
    <ol className="sx-timeline" aria-label={label}>
      {items.map((item) => (
        <li key={item.id}>
          <span
            className={`sx-timeline-marker sx-marker-${item.tone ?? "info"}`}
            aria-hidden="true"
          />
          <div>
            <div className="sx-timeline-heading">
              <strong>{item.title}</strong>
              <time dateTime={item.timestamp}>{item.timestamp}</time>
            </div>
            {item.description && <p>{item.description}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function ChartContainer({
  title,
  description,
  children,
  dataSummary,
  action,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  dataSummary: string;
  action?: ReactNode;
}) {
  const id = useId();
  return (
    <section className="sx-chart-card" aria-labelledby={`${id}-title`}>
      <header>
        <div>
          <h3 id={`${id}-title`}>{title}</h3>
          {description && <p>{description}</p>}
        </div>
        {action}
      </header>
      <div
        className="sx-chart-area"
        role="region"
        aria-label={`${title} visualization`}
        aria-describedby={`${id}-summary`}
      >
        {children}
      </div>
      <p className="sr-only" id={`${id}-summary`}>
        Chart summary: {dataSummary}
      </p>
    </section>
  );
}

export function CodeViewer({
  code,
  language = "text",
  title = "Code",
}: {
  code: string;
  language?: string;
  title?: string;
}) {
  return (
    <figure className="sx-code-viewer">
      <figcaption>
        {title}
        <span>{language}</span>
      </figcaption>
      <pre tabIndex={0} aria-label={`${title}, ${language}`}>
        <code>{code}</code>
      </pre>
    </figure>
  );
}

export function JsonViewer({
  value,
  title = "JSON data",
}: {
  value: unknown;
  title?: string;
}) {
  const formatted = useMemo(() => {
    try {
      return JSON.stringify(value, null, 2) ?? "null";
    } catch {
      return "Unable to serialize this value.";
    }
  }, [value]);
  return <CodeViewer title={title} language="JSON" code={formatted} />;
}

export function MetadataViewer({
  title = "Metadata",
  values,
}: {
  title?: string;
  values: Readonly<
    Record<string, string | number | boolean | null | undefined>
  >;
}) {
  const entries = Object.entries(values).filter(
    (entry): entry is [string, string | number | boolean | null] =>
      entry[1] !== undefined,
  );
  return (
    <section className="sx-metadata">
      <h3>{title}</h3>
      {entries.length ? (
        <dl>
          {entries.map(([key, value]) => (
            <div key={key}>
              <dt>{key.replaceAll("_", " ")}</dt>
              <dd>
                {value === null
                  ? "Not provided"
                  : typeof value === "boolean"
                    ? value
                      ? "Yes"
                      : "No"
                    : String(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="sx-help">No metadata is available.</p>
      )}
    </section>
  );
}

export const radixPrimitives = {
  Accordion: AccordionPrimitive,
  Dialog: DialogPrimitive,
  Select: SelectPrimitive,
  DropdownMenu: DropdownPrimitive,
  Popover: PopoverPrimitive,
  Tabs: TabsPrimitive,
  Checkbox: CheckboxPrimitive,
  RadioGroup: RadioPrimitive,
  Switch: SwitchPrimitive,
  Progress: ProgressPrimitive,
  Tooltip: TooltipPrimitive,
};
