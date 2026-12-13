import { FileText } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { memo, type ReactNode, useMemo } from "react";
import { ScrollArea } from "@/components/controls/ScrollArea";
import type { ChatModel, Line, Status } from "@/models/chats/Chat";
import { placeName } from "@/utils/chats/TroubleUtility";
import { cn } from "@/utils/classes/ClassNameUtility";
import { rise } from "@/utils/motions/MotionUtility";

interface ChatDetailsProps {
  lines: Line[];
  writing: string;            // the key of the line being written, "" when none is
  status: Status;
  model?: ChatModel;
  isPrivate: boolean;
  isMac: boolean;
  onReveal: (file: string) => void;
}

const STATUS: Record<Status, { label: string; dot: string }> = {
  ready: { label: "Ready", dot: "bg-ink" },
  waking: { label: "Waking Up", dot: "animate-[breathe_1.6s_ease-in-out_infinite] bg-soft" },
  unreachable: { label: "Out of Reach", dot: "border border-soft" },
};
const THINKING = { label: "Thinking", dot: "animate-[breathe_1.6s_ease-in-out_infinite] bg-thinking" };
const WRITING = { label: "Writing", dot: "animate-[breathe_1.6s_ease-in-out_infinite] bg-sunday" };

export const ChatDetails = memo(function ChatDetails({ lines, writing, status, model, isPrivate, isMac, onReveal }: ChatDetailsProps) {
  // Only the local model can be out of reach: the Claude models run on the computer that answers.
  const own = model && !model.local ? "ready" : status;
  const { label, dot } = !writing ? STATUS[own] : lines.at(-1)?.text ? WRITING : own === "ready" ? THINKING : STATUS[own];
  const files = useMemo(() => {
    const places = new Map<string, Line["place"]>();
    for (const line of lines) for (const file of line.files) if (!places.has(file)) places.set(file, line.place ?? window.chat.place);
    return [...places];
  }, [lines]);
  const steps = lines.flatMap((line) => line.steps.map((step, i) => ({ key: `${line.key}-${i}`, step, isNow: line.key === writing && !line.text && i === line.steps.length - 1 })));

  return (
    <>
      <div className="drag h-2.5 shrink-0" />
      <ScrollArea className="flex-1" viewportClassName="px-4 pb-4">
        <Section title="Sunday">
          <dl className="text-row">
            <Fact name="Status"><i className={cn("size-2 rounded-full", dot)} />{label}</Fact>
            <Fact name="Working On">{isMac ? "This Mac" : "This PC"}</Fact>
            <Fact name="Chat">{isPrivate ? "Private" : "Saved"}</Fact>
          </dl>
        </Section>
        <Section title="Files">
          {!files.length && <None />}
          <AnimatePresence initial={false}>
            {files.map(([file, place]) => {
              const isHere = place === window.chat.place;
              return (
                <motion.button key={file} type="button" variants={rise} initial="hidden" animate="shown" title={file} disabled={!isHere} onClick={() => onReveal(file)}
                  className="-mx-2 flex min-h-9 w-[calc(100%+1rem)] items-center gap-2.5 rounded-row px-2 text-left text-row transition-colors enabled:hover:bg-well disabled:text-soft">
                  <FileText className="size-4 shrink-0 text-soft" strokeWidth={1.75} />
                  <span className="min-w-0 flex-1 truncate">{file.split(/[\\/]/).pop()}</span>
                  {!isHere && <span className="shrink-0 text-label text-soft">On {placeName(place)}</span>}
                </motion.button>
              );
            })}
          </AnimatePresence>
        </Section>
        <Section title="Steps">
          {!steps.length && <None />}
          <ol className="relative">
            {steps.map(({ key, step, isNow }, i) => (
              <motion.li key={key} variants={rise} initial="hidden" animate="shown" title={step} className="relative flex items-center gap-3 py-1 text-row text-soft">
                {i < steps.length - 1 && <span aria-hidden className="absolute top-1/2 left-[3px] h-full w-px bg-edge" />}
                <i aria-hidden className={cn("relative size-[7px] shrink-0 rounded-full", isNow ? "animate-[breathe_1.6s_ease-in-out_infinite] bg-sunday" : "bg-ink/35")} />
                <span className={cn("truncate", isNow && "text-ink")}>{step}</span>
              </motion.li>
            ))}
          </ol>
        </Section>
      </ScrollArea>
    </>
  );
});

const None = () => <p className="text-row text-soft">None yet</p>;

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-edge py-4 first:border-0 first:pt-1.5">
      <h2 className="mb-2 text-label font-medium text-soft">{title}</h2>
      {children}
    </section>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1">
      <dt className="shrink-0 text-soft">{name}</dt>
      <dd className="flex min-w-0 items-center gap-2 truncate">{children}</dd>
    </div>
  );
}
