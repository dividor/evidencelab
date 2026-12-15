// When a citation's hover card is open and where it sits on screen.

import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';

const CARD_WIDTH = 360;

export interface CardPosition {
  top: number;
  left: number;
}

/**
 * `onShow` runs each time the pointer or focus reaches the badge or the card.
 * Without `enabled` (a citation with no source) the card never opens.
 */
export const useCitationCard = (enabled: boolean, onShow: () => void) => {
  const anchorRef = useRef<HTMLAnchorElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const hideTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [card, setCard] = useState<CardPosition | null>(null);
  // Whether this card's on-screen placement has been settled for this open.
  const placedRef = useRef(false);
  // The language list opens outside the card (the browser draws it), so the
  // pointer "leaves" the card while the reader is choosing. From opening the
  // list until the pointer is back on the card, leaving does not close it.
  const pickerHeld = useRef(false);
  const pickedSinceHeld = useRef(false);

  const show = () => {
    if (hideTimer.current) clearTimeout(hideTimer.current);
    if (!enabled) return;
    onShow();
    const r = anchorRef.current?.getBoundingClientRect();
    if (!r) return;
    // Provisional spot below the badge; the layout effect below flips it above
    // once the real height is known and there is not room underneath.
    placedRef.current = false;
    setCard({ top: r.bottom + 6, left: Math.min(r.left, window.innerWidth - CARD_WIDTH - 12) });
  };
  const hide = () => {
    setCard(null);
    placedRef.current = false;
    pickerHeld.current = false;
  };
  const scheduleHide = () => {
    if (pickerHeld.current) return;
    hideTimer.current = setTimeout(hide, 120);
  };
  const holdForPicker = () => {
    pickerHeld.current = true;
    pickedSinceHeld.current = false;
  };
  const notePicked = () => {
    pickedSinceHeld.current = true;
  };
  // The pointer is on the card again, so leaving it closes the card as usual.
  // Movement on the dropdown itself before a choice is the reader opening it.
  const releasePickerHold = (event: React.MouseEvent) => {
    if (!pickerHeld.current) return;
    const onPicker = (event.target as Element).closest?.('select');
    if (onPicker && !pickedSinceHeld.current) return;
    pickerHeld.current = false;
  };

  // While the language list holds the card open, a press anywhere else is the
  // reader moving on.
  useEffect(() => {
    if (!card) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      if (!pickerHeld.current) return;
      const target = event.target as Node;
      if (cardRef.current?.contains(target) || anchorRef.current?.contains(target)) return;
      hide();
    };
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, [card]);

  // Highlight enrichment re-renders these badges constantly. If the pointer is
  // already resting on one, no pointer event fires for the new node, so the
  // card would only appear after the user moved (or clicked). Re-open it here.
  useEffect(() => {
    if (card || !anchorRef.current) return;
    if (anchorRef.current.matches(':hover')) show();
  });

  // Keep the card on screen: flip above the citation when it would overflow
  // the bottom. Runs once per open (placedRef), never in a setCard→effect→
  // setCard loop, which froze the page.
  useLayoutEffect(() => {
    const el = cardRef.current;
    const anchor = anchorRef.current;
    if (!card || !el || !anchor || placedRef.current) return;
    placedRef.current = true;
    const height = el.offsetHeight;
    const a = anchor.getBoundingClientRect();
    const room = window.innerHeight - a.bottom - 12;
    if (height > room && a.top > room) {
      setCard({ top: Math.max(8, a.top - height - 6), left: card.left });
    }
  }, [card]);

  return {
    anchorRef,
    cardRef,
    card,
    show,
    scheduleHide,
    holdForPicker,
    notePicked,
    releasePickerHold,
  };
};
