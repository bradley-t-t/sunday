import type { Transition, Variants } from "motion/react";

// What everything moves on. MotionConfig in ChatView drops every move and keeps the fades when the
// system asks for reduced motion.
export const spring: Transition = { type: "spring", stiffness: 380, damping: 32 };
// The ring's way between the greeting and the composer, slower because it is long.
export const travel: Transition = { type: "spring", stiffness: 220, damping: 30 };
export const fade: Transition = { duration: 0.18, ease: "easeOut" };

// A line or a row coming in and going out.
export const rise: Variants = {
  hidden: { opacity: 0, y: 8 },
  shown: { opacity: 1, y: 0, transition: { ...spring, opacity: fade } },
  gone: { opacity: 0, transition: fade },
};

// One glyph turning into another in the same place.
export const morph: Variants = {
  hidden: { opacity: 0, scale: 0.6 },
  shown: { opacity: 1, scale: 1, transition: spring },
  gone: { opacity: 0, scale: 0.6, transition: { duration: 0.12 } },
};
