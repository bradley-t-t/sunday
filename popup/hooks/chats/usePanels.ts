import { useEffect, useState } from "react";

type Panel = "side" | "detail";

// The names under which a closed panel is remembered, and the width below which there is no room
// for it beside the chat.
const PANELS: Record<Panel, { name: string; room: number }> = {
  side: { name: "side-off", room: 760 },
  detail: { name: "detail-off", room: 1060 },
};

const readClosed = () => new Set<string>(JSON.parse(localStorage.getItem("closed") ?? "[]"));
const fits = (panel: Panel) => window.innerWidth >= PANELS[panel].room;
const isOpenAtRest = (panel: Panel) => fits(panel) && !readClosed().has(PANELS[panel].name);

// Which side panels show. One that is opened without room for it lies over the chat.
export function usePanels() {
  const read = () => ({
    side: { isOpen: isOpenAtRest("side"), isOver: !fits("side") },
    detail: { isOpen: isOpenAtRest("detail"), isOver: !fits("detail") },
  });
  const [panels, setPanels] = useState(read);

  useEffect(() => {
    const fit = () => setPanels(read());
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);

  const set = (panel: Panel, isOpen: boolean) => setPanels((now) => ({ ...now, [panel]: { ...now[panel], isOpen } }));
  const toggle = (panel: Panel) => {
    const isOpen = !panels[panel].isOpen, closed = readClosed();
    if (isOpen) closed.delete(PANELS[panel].name);
    else closed.add(PANELS[panel].name);
    localStorage.setItem("closed", JSON.stringify([...closed]));
    // Two panels over the chat at once would cover it.
    if (isOpen) for (const other of ["side", "detail"] as const) if (other !== panel && panels[other].isOver) set(other, false);
    set(panel, isOpen);
  };
  // Puts away what lies over the chat, without remembering it as closed.
  const stepAside = () => setPanels((now) => ({
    side: { ...now.side, isOpen: now.side.isOpen && !now.side.isOver },
    detail: { ...now.detail, isOpen: now.detail.isOpen && !now.detail.isOver },
  }));
  return { ...panels, toggle, stepAside };
}
