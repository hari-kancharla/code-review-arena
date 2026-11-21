import { Fragment } from "react";

/** A case id that may break after an underscore, so a long id wraps between its words. */
export function CaseId({ id }: { id: string }) {
  const parts = id.split("_");
  return (
    <>
      {parts.map((part, index) => (
        <Fragment key={index}>
          {part}
          {index < parts.length - 1 ? (
            <>
              _<wbr />
            </>
          ) : null}
        </Fragment>
      ))}
    </>
  );
}
