import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// The theme's own names. Without them a text size and a text color would replace each other.
const merge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["greeting", "body", "row", "label"],
      radius: ["composer", "card", "row"],
      shadow: ["lift"],
    },
  },
});

// Joins class names; of two that set the same thing, the later one wins.
export const cn = (...names: ClassValue[]) => merge(clsx(names));
