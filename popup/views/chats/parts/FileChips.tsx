import { FileText } from "lucide-react";
import type { Place } from "@/models/chats/Chat";
import { placeName } from "@/utils/chats/TroubleUtility";

// A file can be shown only on the computer that wrote it.
export function FileChips({ files, place = window.chat.place, onReveal }: { files: string[]; place?: Place; onReveal: (file: string) => void }) {
  const isHere = place === window.chat.place;
  return (
    <ul className="mt-3 flex flex-wrap gap-2">
      {files.map((file) => (
        <li key={file} className="max-w-full">
          <button type="button" disabled={!isHere} title={file} onClick={() => onReveal(file)}
            className="flex h-9 max-w-72 items-center gap-2 rounded-row border border-edge bg-panel px-3 text-row transition-colors duration-150 enabled:hover:bg-well">
            <FileText className="size-4 shrink-0 text-soft" strokeWidth={1.75} />
            <span className="truncate">{file.split(/[\\/]/).pop()}</span>
            {!isHere && <span className="shrink-0 text-label text-soft">On {placeName(place)}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}
