import { ScrollArea as Parts } from "radix-ui";
import type { ComponentProps, Ref } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

interface ScrollAreaProps extends ComponentProps<typeof Parts.Root> {
  viewportRef?: Ref<HTMLDivElement>;   // the element that scrolls
  viewportClassName?: string;
}

export function ScrollArea({ className, viewportRef, viewportClassName, children, ...rest }: ScrollAreaProps) {
  return (
    <Parts.Root type="scroll" className={cn("relative min-h-0 overflow-hidden", className)} {...rest}>
      {/* Radix lays the content out as a table, which lets a long title widen it past the panel. */}
      <Parts.Viewport ref={viewportRef} className={cn("size-full [&>div]:block!", viewportClassName)}>{children}</Parts.Viewport>
      <Parts.Scrollbar orientation="vertical" className="flex w-2.5 touch-none p-0.5 select-none">
        <Parts.Thumb className="relative flex-1 rounded-full bg-ink/25 hover:bg-ink/40" />
      </Parts.Scrollbar>
    </Parts.Root>
  );
}
