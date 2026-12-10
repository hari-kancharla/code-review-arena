import { CopyButton } from "../home/CopyButton";
import f from "./forms.module.css";

/** A flag or path up to this long stays in one piece. */
const LONG_TOKEN = 28;
/** A bare identifier longer than this cannot fit a phone line and may break at an underscore. */
const LONG_NAME = 40;

/** A token cut after each `mark` that sits between two word characters. */
function segments(token: string, mark: string) {
  const out: string[] = [];
  let start = 0;
  for (let at = 1; at < token.length - 1; at++) {
    if (token[at] === mark && /\w/.test(token[at - 1]) && /\w/.test(token[at + 1])) {
      out.push(token.slice(start, at + 1));
      start = at + 1;
    }
  }
  out.push(token.slice(start));
  return out;
}

/**
 * The command's own text. A flag or a short path stays in one piece, so a line never
 * breaks at a hyphen inside it. A long path may break between its directories and a
 * very long identifier at an underscore, instead of mid-word.
 */
function Breakable({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\s+)/).map((token, index) => {
        if (!token.trim()) return token;
        if (token.length <= LONG_TOKEN) {
          return (
            <span className={f.token} key={index}>
              {token}
            </span>
          );
        }
        const mark = token.includes("/") ? "/" : token.length > LONG_NAME && /^[\w.-]+$/.test(token) ? "_" : null;
        if (!mark) return token;
        return (
          <span key={index}>
            {segments(token, mark).map((part, at) => (
              <span key={at}>
                {at ? <wbr /> : null}
                <span className={part.length <= LONG_TOKEN ? f.token : undefined}>{part}</span>
              </span>
            ))}
          </span>
        );
      })}
    </>
  );
}

/** A line starts a new command unless the line before it ended in a backslash. */
const startsCommand = (lines: string[], index: number) => index === 0 || !lines[index - 1].trimEnd().endsWith("\\");

/**
 * One command, or a short script, on the dark frame with a single copy button.
 * The prompt is drawn, not part of the text, so selecting or copying gives a
 * command that runs as it is.
 */
export function CommandFrame({ label, command }: { label: string; command: string }) {
  const lines = command.split("\n");
  return (
    <figure className={f.frame} data-theme="dark">
      <figcaption>
        <span>{label}</span>
        <CopyButton className={f.copy} value={command} />
      </figcaption>
      <pre>
        {lines.map((line, index) => (
          <span className={f.cmdLine} key={index}>
            <span aria-hidden="true" className={f.prompt}>
              {startsCommand(lines, index) ? "$ " : "  "}
            </span>
            <Breakable text={line} />
          </span>
        ))}
      </pre>
    </figure>
  );
}

/** A one-line command inside a list line: mono text and a copy button, no frame. */
export function CommandLine({ command }: { command: string }) {
  return (
    <span className={f.cmd}>
      <code>
        <span aria-hidden="true" className={f.prompt}>
          {"$ "}
        </span>
        <Breakable text={command} />
      </code>
      <CopyButton className={f.copy} value={command} />
    </span>
  );
}
