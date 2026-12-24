import { Check } from "lucide-react";
import { DropdownMenu as Parts } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

export const DropdownMenu = Parts.Root;
export const DropdownMenuTrigger = Parts.Trigger;
export const DropdownMenuRadioGroup = Parts.RadioGroup;

export function DropdownMenuContent({ className, sideOffset = 6, ...rest }: ComponentProps<typeof Parts.Content>) {
  return (
    <Parts.Portal>
      <Parts.Content sideOffset={sideOffset} collisionPadding={10}
        className={cn("pop z-50 min-w-48 rounded-card border border-edge bg-raised p-1.5 text-ink shadow-lift backdrop-blur-2xl outline-none", className)} {...rest} />
    </Parts.Portal>
  );
}

export function DropdownMenuLabel({ className, ...rest }: ComponentProps<typeof Parts.Label>) {
  return <Parts.Label className={cn("px-2.5 py-1.5 text-label text-soft", className)} {...rest} />;
}

export function DropdownMenuRadioItem({ className, children, ...rest }: ComponentProps<typeof Parts.RadioItem>) {
  return (
    <Parts.RadioItem className={cn("relative flex min-h-8 cursor-pointer items-center rounded-row py-2 pr-9 pl-2.5 text-row outline-none select-none data-disabled:cursor-default data-disabled:opacity-45 data-highlighted:bg-well", className)} {...rest}>
      {children}
      <Parts.ItemIndicator className="absolute right-2.5"><Check className="size-4" strokeWidth={2} /></Parts.ItemIndicator>
    </Parts.RadioItem>
  );
}
