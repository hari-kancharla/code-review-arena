"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { Transcript } from "../../data/cliTranscripts";
import { reducedMotion } from "../../lib/motion";
import s from "./HeroTerminal.module.css";

const HOLD_MS = 5200;

/**
 * Replays recorded `arena` sessions: the command types itself, the real output
 * prints line by line, then the next session takes over. Pause freezes the typing
 * and the rotation where they are and Play resumes them; the tabs switch by click or
 * arrow key.
 */
export function HeroTerminal({ sessions }: { sessions: Transcript[] }) {
  const [active, setActive] = useState(0);
  const [typed, setTyped] = useState(0);
  const [shown, setShown] = useState(0);
  const [done, setDone] = useState(false);
  const [paused, setPaused] = useState(false);
  const [visible, setVisible] = useState(false);
  const [copied, setCopied] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const tabsRef = useRef<HTMLDivElement>(null);

  const session = sessions[active];
  const commandText = session.display.join("\n");

  // Start only once the terminal is on screen, and stop when it leaves.
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const io = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), {
      threshold: 0.35,
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // Reset when the session changes.
  useEffect(() => {
    if (reducedMotion()) {
      setTyped(commandText.length);
      setShown(session.lines.length);
      setDone(true);
      return;
    }
    setTyped(0);
    setShown(0);
    setDone(false);
  }, [active, commandText.length, session.lines.length]);

  // Type the command, then print the output.
  useEffect(() => {
    if (!visible || done || paused) return;
    let timer = 0;
    if (typed < commandText.length) {
      const next = commandText[typed];
      const pause = next === "\n" ? 150 : next === " " ? 26 : 13 + Math.random() * 22;
      timer = window.setTimeout(() => setTyped((value) => value + 1), typed === 0 ? 520 : pause);
    } else if (shown < session.lines.length) {
      timer = window.setTimeout(() => setShown((value) => value + 1), shown === 0 ? 620 : 150);
    } else {
      timer = window.setTimeout(() => setDone(true), 240);
    }
    return () => window.clearTimeout(timer);
  }, [visible, done, paused, typed, shown, commandText, session.lines.length]);

  // Move to the next session after a hold, unless paused.
  useEffect(() => {
    if (!done || paused || !visible || reducedMotion() || sessions.length < 2) return;
    const timer = window.setTimeout(() => setActive((value) => (value + 1) % sessions.length), HOLD_MS);
    return () => window.clearTimeout(timer);
  }, [done, paused, visible, sessions.length]);

  // Keep the newest output in view.
  useEffect(() => {
    const body = bodyRef.current;
    if (body) body.scrollTop = body.scrollHeight;
  }, [typed, shown, done]);

  const select = useCallback((index: number) => setActive(index), []);

  const onTabKey = (event: React.KeyboardEvent) => {
    const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    event.preventDefault();
    const next = (active + delta + sessions.length) % sessions.length;
    setActive(next);
    tabsRef.current?.querySelectorAll<HTMLButtonElement>("button")[next]?.focus();
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(session.command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  const typing = typed < commandText.length;

  return (
    <div
      className={s.root}
      data-done={done ? "" : undefined}
      data-paused={paused ? "" : undefined}
      ref={rootRef}
    >
      <div className={s.chrome}>
        <span aria-hidden="true" className={s.dots}>
          <i />
          <i />
          <i />
        </span>
        <span className={s.title}>arena · recorded session</span>
        <button
          aria-label={paused ? "Play the recorded sessions" : "Pause the recorded sessions"}
          className={`${s.copy} ${s.pause}`}
          onClick={() => setPaused((value) => !value)}
          type="button"
        >
          {paused ? "Play" : "Pause"}
        </button>
        <button className={s.copy} onClick={copy} type="button">
          {copied ? "Copied" : "Copy command"}
        </button>
      </div>

      <div aria-label="Recorded sessions" className={s.tabs} onKeyDown={onTabKey} ref={tabsRef} role="tablist">
        {sessions.map((item, index) => (
          <button
            aria-controls="hero-terminal-panel"
            aria-selected={index === active}
            className={s.tab}
            id={`hero-terminal-tab-${item.id}`}
            key={item.id}
            onClick={() => select(index)}
            role="tab"
            tabIndex={index === active ? 0 : -1}
            type="button"
          >
            {item.tab}
            {index === active ? (
              <span
                aria-hidden="true"
                className={s.progress}
                data-run={done && !paused && visible ? "" : undefined}
                style={{ animationDuration: `${HOLD_MS}ms` }}
              />
            ) : null}
          </button>
        ))}
      </div>

      <div
        aria-labelledby={`hero-terminal-tab-${session.id}`}
        className={s.body}
        id="hero-terminal-panel"
        ref={bodyRef}
        role="tabpanel"
        tabIndex={0}
      >
        {/* Screen readers get the whole session at once instead of a character stream. */}
        <p className="ui-visually-hidden">
          {`$ ${session.command}\n${session.lines.map((line) => line.text).join("\n")}`}
        </p>
        <noscript>
          <style>{"[data-terminal-live]{display:none}"}</style>
          <pre className={s.screen}>{`$ ${commandText}\n${session.lines.map((line) => line.text).join("\n")}`}</pre>
        </noscript>
        <pre aria-hidden="true" className={s.screen} data-terminal-live="">
          <span className={s.prompt}>$ </span>
          <span className={s.command}>{commandText.slice(0, typed)}</span>
          {typing || (!done && shown === 0) ? <span className={s.cursor} /> : null}
          {session.lines.slice(0, shown).map((line, index) => (
            <span className={s.line} data-tone={line.tone ?? "out"} key={`${session.id}-${index}`}>
              {line.text}
            </span>
          ))}
          {done ? (
            <span className={s.line} data-tone="dim">
              <span className={s.prompt}>$ </span>
              <span className={s.cursor} />
            </span>
          ) : null}
        </pre>
      </div>

      <div className={s.verdict} data-show={done ? "" : undefined} data-tone={session.verdict.tone}>
        <i aria-hidden="true" />
        <span>{session.verdict.label}</span>
        <small>Recorded output · audit_v1</small>
      </div>
    </div>
  );
}
