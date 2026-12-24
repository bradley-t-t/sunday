import { type ComponentProps, type ReactNode, useEffect, useRef } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

const HOLD_MS = 380;             // a key held this long starts repeating
const REPEAT_MS = 130;           // and then repeats this often

interface RemoteKeyProps extends Omit<ComponentProps<"button">, "children" | "onClick"> {
  label: string;                // what it does, for the tooltip and VoiceOver
  children: ReactNode;
  onPress: () => void;
  repeats?: boolean;            // held, it keeps pressing, like an arrow or volume key
  lit?: boolean;                // the ink filled in, for a TV that's on
  failed?: boolean;             // its last press failed: it flashes trouble red
  hint?: string;                // the keyboard key that does the same
  shape?: "round" | "tile" | "bare";
}

// One button on a remote. It acts the moment it is pressed rather than when it is let go, the way a
// remote's buttons do, and a key that repeats keeps going while it's held.
export function RemoteKey({ label, children, onPress, repeats, lit, failed, hint, shape = "round", className, disabled, ...rest }: RemoteKeyProps) {
  const timer = useRef(0);
  const stop = () => { window.clearTimeout(timer.current); timer.current = 0; };
  useEffect(() => stop, []);

  const down = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0 || disabled) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    onPress();
    if (!repeats) return;
    const again = () => { onPress(); timer.current = window.setTimeout(again, REPEAT_MS); };
    timer.current = window.setTimeout(again, HOLD_MS);
  };

  return (
    <button type="button" aria-label={label} title={hint ? `${label} (${hint})` : label} disabled={disabled}
      onPointerDown={down} onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop}
      // A key pressed from the keyboard, with Space or Return on the focused button.
      onClick={(e) => { if (e.detail === 0) onPress(); }}
      className={cn(
        "no-drag group/key relative inline-flex shrink-0 touch-manipulation items-center justify-center gap-2 text-ink outline-none select-none",
        "transition-[background-color,color,scale,box-shadow] duration-150 ease-out active:scale-[.93] active:duration-75",
        "focus-visible:ring-2 focus-visible:ring-sunday disabled:pointer-events-none disabled:opacity-35 [&_svg]:shrink-0",
        shape === "round" && "size-(--key) rounded-full bg-well hover:bg-edge active:bg-edge [&_svg]:size-[calc(var(--key)*.36)]",
        shape === "tile" && "rounded-card bg-well hover:bg-edge active:bg-edge [&_svg]:size-5",
        shape === "bare" && "hover:bg-ink/5 active:bg-ink/10 [&_svg]:size-[calc(var(--key)*.4)]",
        lit && "bg-sunday text-ground hover:bg-sunday/85 active:bg-sunday/75",
        failed && "animate-[key-failed_900ms_ease-out]",
        className)}
      {...rest}>
      {children}
    </button>
  );
}
