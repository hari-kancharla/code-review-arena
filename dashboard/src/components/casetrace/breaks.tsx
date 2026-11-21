import { Fragment, type ReactNode } from "react";

/**
 * Text with a break opportunity after every slash and underscore, so a long path or
 * case id wraps between its parts instead of in the middle of a word.
 */
export function withBreaks(text: string): ReactNode {
  const parts = text.split(/(?<=[/_])/);
  return parts.map((part, index) => (
    <Fragment key={index}>
      {part}
      {index < parts.length - 1 ? <wbr /> : null}
    </Fragment>
  ));
}
