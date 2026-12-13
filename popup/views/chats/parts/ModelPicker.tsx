import { ChevronDown, Lock } from "lucide-react";
import { Button } from "@/components/controls/Button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@/components/controls/DropdownMenu";
import type { ChatModel } from "@/models/chats/Chat";

interface ModelPickerProps {
  models: ChatModel[];
  model: ChatModel;
  isPrivate: boolean;
  onPick: (id: string) => void;
}

export function ModelPicker({ models, model, isPrivate, onPick }: ModelPickerProps) {
  const shown = isPrivate ? [model] : models;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button aria-label={`Model: ${model.name}`} className="group max-w-52 gap-1.5 px-2.5 text-ink">
          <span className="truncate">{model.name}</span>
          <ChevronDown className="size-3.5 text-soft transition-transform duration-200 group-data-[state=open]:rotate-180" />
        </Button>
      </DropdownMenuTrigger>
      {/* What is typed next is the message, not another press of this button. */}
      <DropdownMenuContent align="end" className="w-72" onCloseAutoFocus={(e) => { e.preventDefault(); document.querySelector("textarea")?.focus(); }}>
        <DropdownMenuLabel>Model</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={model.id} onValueChange={onPick}>
          {shown.map(({ id, name, detail }) => (
            <DropdownMenuRadioItem key={id} value={id} textValue={name}>
              <span className="flex min-w-0 flex-col">
                <span className="font-medium">{name}</span>
                <span className="text-label text-soft">{detail}</span>
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        {isPrivate && (
          <p className="mx-2.5 mt-1.5 flex items-start gap-2 border-t border-edge pt-2.5 pb-1.5 text-label text-soft">
            <Lock className="mt-0.5 size-3 shrink-0" />
            Private chats stay on this model.
          </p>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
