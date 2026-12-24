import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

const looks = cva(
  "no-drag inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap font-medium select-none transition-[background-color,color,opacity] duration-150 disabled:pointer-events-none disabled:opacity-40 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        solid: "bg-sunday text-ground hover:opacity-85",
        outline: "border border-edge text-ink hover:bg-well",
        ghost: "text-soft hover:bg-well hover:text-ink data-[state=open]:bg-well data-[state=open]:text-ink",
        trouble: "text-trouble-ink hover:bg-trouble/10",
      },
      size: {
        text: "h-8 rounded-row px-3 text-row",
        icon: "size-8 rounded-row",
        round: "size-9 rounded-full",
      },
    },
    defaultVariants: { variant: "ghost", size: "text" },
  },
);

type ButtonProps = ComponentProps<"button"> & VariantProps<typeof looks>;

export function Button({ className, variant, size, type = "button", ...rest }: ButtonProps) {
  return <button type={type} className={cn(looks({ variant, size }), className)} {...rest} />;
}
