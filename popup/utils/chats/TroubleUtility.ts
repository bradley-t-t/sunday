import type { Place, Trouble } from "@/models/chats/Chat";

const PLACES: Record<Place, string> = { mac: "the Mac", pc: "the PC", core: "the Core" };

export const placeName = (place?: Place) => (place ? PLACES[place] : undefined) ?? "another device";

// What went wrong with a reply, and what to do about it. `place` is the computer that was writing it.
export function troubleText(trouble: Trouble, place?: Place): string {
  switch (trouble) {
    case "unreachable": return "Sunday is out of reach right now. The computer she runs on may be asleep or off.";
    case "unsent": return "That one didn't reach Sunday. Try it again.";
    case "signedOut": return `Claude is signed out on ${place ? placeName(place) : "the computer that answers"}. Sign in to Claude Code there, or pick Sunday's own model.`;
    case "limit": return "The Claude plan has reached its limit for now. Sunday's own model still answers.";
    default: return "Something went wrong with that one. Try it again.";
  }
}
