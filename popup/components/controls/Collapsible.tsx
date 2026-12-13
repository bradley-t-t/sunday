import { Collapsible as Parts } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";

export const Collapsible = Parts.Root;
export const CollapsibleTrigger = Parts.Trigger;

export function CollapsibleContent({ className, ...rest }: ComponentProps<typeof Parts.Content>) {
  return <Parts.Content className={cn("fold overflow-hidden", className)} {...rest} />;
}
