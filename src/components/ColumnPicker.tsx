import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Check, ChevronDown } from "lucide-react";

export type ColumnGroup = "متغیرها" | "شاخص‌ها" | "زیردسته‌ها";

export type ColumnOption = {
  key: string;
  label: string;
  group: ColumnGroup;
};

export const columnGroups: ColumnGroup[] = [
  "متغیرها",
  "شاخص‌ها",
  "زیردسته‌ها",
];

const MENU_WIDTH = 236;

export function ColumnPicker({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: string;
  options: readonly ColumnOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<CSSProperties>({});
  const rootRef = useRef<HTMLSpanElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const current = options.find((option) => option.key === value);

  function openMenu() {
    const rect = rootRef.current?.getBoundingClientRect();
    if (!rect) return;
    const left = Math.min(
      Math.max(8, rect.right - MENU_WIDTH),
      window.innerWidth - MENU_WIDTH - 8,
    );
    const below = window.innerHeight - rect.bottom;
    const style: CSSProperties = { left };
    if (below >= 220) {
      style.top = rect.bottom + 6;
      style.maxHeight = Math.min(320, below - 16);
    } else {
      style.bottom = window.innerHeight - rect.top + 6;
      style.maxHeight = Math.min(320, rect.top - 16);
    }
    setPosition(style);
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      const target = event.target as Node | null;
      if (
        target &&
        (rootRef.current?.contains(target) || menuRef.current?.contains(target))
      )
        return;
      setOpen(false);
    };
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        rootRef.current?.querySelector("button")?.focus();
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", keydown);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", keydown);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  return (
    <span className="column-picker" ref={rootRef}>
      <button
        type="button"
        className="column-picker-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`${ariaLabel}: ${current?.label ?? value}`}
        title="تغییر متغیر، شاخص یا زیردستهٔ این ستون"
        onClick={() => {
          if (open) setOpen(false);
          else openMenu();
        }}
      >
        <span>{current?.label ?? value}</span>
        <ChevronDown aria-hidden="true" />
      </button>
      {open && (
        <div
          ref={menuRef}
          className="column-picker-menu"
          role="menu"
          aria-label={ariaLabel}
          style={{ ...position, width: MENU_WIDTH }}
        >
          {columnGroups.map((group) => (
            <div className="column-picker-group" key={group}>
              <span className="column-picker-group-title">{group}</span>
              {options
                .filter((option) => option.group === group)
                .map((option) => (
                  <button
                    key={option.key}
                    type="button"
                    role="menuitemradio"
                    aria-checked={option.key === value}
                    className={`column-picker-option ${
                      option.key === value ? "selected" : ""
                    }`}
                    onClick={() => {
                      onChange(option.key);
                      setOpen(false);
                    }}
                  >
                    <span>{option.label}</span>
                    {option.key === value && <Check aria-hidden="true" />}
                  </button>
                ))}
            </div>
          ))}
        </div>
      )}
    </span>
  );
}

export function loadColumns<T extends string>(
  storageKey: string,
  defaults: readonly T[],
  options: readonly { key: T }[],
): T[] {
  if (typeof window === "undefined") return [...defaults];
  try {
    const parsed = JSON.parse(
      window.localStorage.getItem(storageKey) ?? "null",
    ) as unknown;
    if (
      Array.isArray(parsed) &&
      parsed.length === defaults.length &&
      parsed.every(
        (key) =>
          typeof key === "string" &&
          options.some((option) => option.key === key),
      )
    ) {
      return parsed as T[];
    }
  } catch {}
  return [...defaults];
}

export function saveColumns<T extends string>(
  storageKey: string,
  columns: readonly T[],
) {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(columns));
  } catch {}
}
