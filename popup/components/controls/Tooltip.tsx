import { Tooltip as Parts } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";

export const TooltipProvider = Parts.Provider;

interface TooltipProps {
  label: ReactNode;
  side?: ComponentProps<typeof Parts.Content>["side"];
  children: ReactNode;
}

// `children` is the one control the label is about.
export function Tooltip({ label, side = "bottom", children }: TooltipProps) {
  return (
    <Parts.Root>
      <Parts.Trigger asChild>{children}</Parts.Trigger>
      <Parts.Portal>
        <Parts.Content side={side} sideOffset={6} collisionPadding={10}
          className="z-50 max-w-64 rounded-row bg-ink px-2.5 py-1.5 text-label text-ground select-none">
          {label}
        </Parts.Content>
      </Parts.Portal>
    </Parts.Root>
  );
}
