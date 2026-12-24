import { ArrowRight, LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/controls/Button";
import type { Lock } from "@/models/chats/Chat";

const PASSPHRASE_MIN = 16;    // ChatVaultService.js holds the owner to it too

const TROUBLE = {
  short: `Use at least ${PASSPHRASE_MIN} characters. Four or five unrelated words work well.`,
  different: "The two don't match.",
  wrong: "That isn't the passphrase.",
  failed: "Sunday couldn't be reached. Try again.",
};

// Where the message field is once the private chats are open: their passphrase, typed twice when it is being chosen.
export function PrivateLock({ lock }: { lock: Lock }) {
  const isNew = lock === "new";
  const [isBusy, setIsBusy] = useState(false);
  const [trouble, setTrouble] = useState<keyof typeof TROUBLE | "">("");
  const first = useRef<HTMLInputElement>(null), again = useRef<HTMLInputElement>(null);

  useEffect(() => { if (!isBusy) first.current?.focus(); }, [lock, isBusy]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const typed = first.current!.value;
    if (isBusy || !typed) return;
    if (isNew && typed.trim().length < PASSPHRASE_MIN) return setTrouble("short");
    if (isNew && !again.current!.value) return again.current!.focus();
    if (isNew && typed !== again.current!.value) return setTrouble("different");
    setTrouble("");
    setIsBusy(true);
    const why = await window.chat.unlock(typed);
    setIsBusy(false);
    setTrouble(why);
    if (why === "wrong" && first.current) first.current.value = "";
  };

  const field = "h-9 w-full min-w-0 bg-transparent pl-3 outline-none placeholder:text-soft disabled:opacity-50";
  return (
    <form onSubmit={submit} className="relative rounded-composer border border-edge bg-raised p-[8px] shadow-lift transition-[border-color] duration-200 focus-within:border-sunday/60">
      <div className="flex items-end gap-1.5">
        <div className="flex min-w-0 flex-1 flex-col">
          <input ref={first} type="password" autoComplete="off" aria-label="Passphrase" placeholder={isNew ? "New Passphrase" : "Passphrase"} aria-invalid={!!trouble} aria-describedby="lock-trouble"
            disabled={isBusy || lock === "unknown"} onChange={() => setTrouble("")} className={field} />
          {isNew && <>
            <div className="my-1 ml-3 border-t border-edge" />
            <input ref={again} type="password" autoComplete="off" aria-label="Passphrase Again" placeholder="Passphrase Again" disabled={isBusy} onChange={() => setTrouble("")} className={field} />
          </>}
        </div>
        <Button type="submit" variant="solid" size="round" disabled={isBusy || lock === "unknown"} aria-label={isNew ? "Set Passphrase" : "Unlock"} title={isNew ? "Set Passphrase" : "Unlock"}>
          {isBusy ? <LoaderCircle className="size-4.5 animate-spin" /> : <ArrowRight className="size-4.5" strokeWidth={2.25} />}
        </Button>
      </div>
      <p id="lock-trouble" role="alert" className="absolute inset-x-0 top-full pt-2 text-center text-label text-trouble-ink">{trouble && TROUBLE[trouble]}</p>
    </form>
  );
}
