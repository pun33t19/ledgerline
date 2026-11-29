import * as Switch from "@radix-ui/react-switch";
import type { Controls } from "../api/types";
import { CONTROLS } from "../lib/controls";

interface Props {
  value: Controls;
  onChange: (value: Controls) => void;
  relevant?: string[];
}

export function ControlSwitches({ value, onChange, relevant = [] }: Props) {
  return (
    <fieldset>
      <legend className="mb-4 text-[1.2rem] font-medium tracking-[-0.02em]">Ledgerline's controls</legend>
      <ul className="space-y-4">
        {CONTROLS.map((control) => {
          const id = `control-${control.key}`;
          const matters = relevant.includes(control.key);
          return (
            <li key={control.key} className="flex gap-3">
              <Switch.Root
                id={id}
                checked={value[control.key] ?? true}
                onCheckedChange={(checked) => onChange({ ...value, [control.key]: checked })}
                className="relative mt-0.5 h-5 w-9 shrink-0 cursor-pointer rounded-full border border-muted bg-paper-3 transition-colors duration-[120ms] before:absolute before:-inset-3 before:content-[''] data-[state=checked]:border-accent data-[state=checked]:bg-accent"
              >
                <Switch.Thumb className="block h-3.5 w-3.5 translate-x-[3px] rounded-full bg-muted transition-transform duration-[120ms] data-[state=checked]:translate-x-[17px] data-[state=checked]:bg-accent-ink" />
              </Switch.Root>
              <label htmlFor={id} className="max-w-prose cursor-pointer">
                <span className="text-sm font-medium">{control.name}</span>
                {matters && <span className="chip chip-cool ml-2 align-middle text-xs">matters here</span>}
                <span className="mt-0.5 block text-sm text-muted">{control.explain}</span>
              </label>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}
