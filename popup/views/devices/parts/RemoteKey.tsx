import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

interface RemoteKeyProps extends Omit<ComponentProps<"button">, "children"> {
  label: string;                // what it does, for the tooltip and VoiceOver
  children: ReactNode;
  shape?: "round" | "wide" | "pad";
}

// One button on a remote: a quiet well that darkens on hover and sinks a little when pressed.
export function RemoteKey({ label, children, shape = "round", className, ...rest }: RemoteKeyProps) {
  return (
    <button type="button" title={label} aria-label={label}
      className={cn("no-drag inline-flex shrink-0 items-center justify-center gap-2 bg-well text-ink transition-[background-color,scale,opacity] duration-150 select-none hover:bg-edge active:scale-95 disabled:pointer-events-none disabled:opacity-40 [&_svg]:size-[18px] [&_svg]:shrink-0",
        shape === "round" && "size-12 rounded-full",
        shape === "wide" && "h-11 rounded-full px-4 text-row font-medium",
        shape === "pad" && "rounded-none bg-transparent hover:bg-edge",
        className)}
      {...rest}>
      {children}
    </button>
  );
}
