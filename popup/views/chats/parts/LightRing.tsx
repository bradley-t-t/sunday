import { useEffect, useRef, useState } from "react";
import { drawRing } from "./LightRingDrawing";
import type { Activity } from "@/models/chats/Chat";
import { cn } from "@/utils/classes/ClassNameUtility";

interface LightRingProps {
  activity: Activity;
  level: () => number;        // the microphone's level, 0 to 1, read on every frame
  size: "large" | "small";
  className?: string;         // gives it its place and its width and height
}

const COLORS: Record<Activity, string> = { resting: "text-sunday", thinking: "text-thinking", writing: "text-sunday", dictating: "text-owner" };

export function LightRing({ activity, level, size, className }: LightRingProps) {
  const box = useRef<HTMLDivElement>(null);
  const now = useRef({ activity, level, size });
  const ring = useRef<ReturnType<typeof drawRing>>(null);
  const [isPlain, setIsPlain] = useState(false);

  useEffect(() => {
    now.current = { activity, level, size };
    ring.current?.wake();
  }, [activity, level, size]);

  useEffect(() => {
    // A canvas whose context was given up can't be drawn on again, so every start makes its own.
    const canvas = document.createElement("canvas");
    canvas.className = "absolute inset-0 size-full";
    box.current?.append(canvas);
    const show = (isDrawn: boolean) => {
      canvas.style.visibility = isDrawn ? "" : "hidden";
      setIsPlain(!isDrawn);
    };
    ring.current = drawRing(canvas, () => ({ ...now.current, level: now.current.level() }), show);
    show(ring.current !== null);
    return () => {
      ring.current?.dispose();
      ring.current = null;
      canvas.remove();
    };
  }, []);

  return (
    <div aria-hidden className={cn("pointer-events-none", COLORS[activity], className)}>
      <div ref={box} className="relative size-full">
        {isPlain && <div className="absolute inset-[18%] rounded-full border border-current opacity-75 transition-[border-color] duration-400" />}
      </div>
    </div>
  );
}
