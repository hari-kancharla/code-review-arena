import Link from "next/link";

import { diffRows, evidence } from "../../lib/homeEvidence";
import { SectionHead } from "./SectionHead";
import s from "./Why.module.css";

const short = (hash: string | null) => (hash ? `${hash.slice(0, 10)}…${hash.slice(-6)}` : "not recorded");

function DetectFigure() {
  const bug = evidence.featured_case.bug_files[0];
  const range = bug?.line_ranges[0];
  // The hunk body of the real case diff, numbered as the reviewer sees the new file.
  const rows = diffRows(evidence.featured_case.diff).filter((row) => row.kind !== "file" && row.kind !== "hunk");
  let line = 0;
  const numbered = rows.map((row) => {
    if (row.kind !== "del") line += 1;
    return { ...row, n: row.kind === "del" ? null : line };
  });
  return (
    <div className={`${s.figure} ${s.detect}`} role="img" aria-label={`The seeded bug sits on lines ${range?.start} to ${range?.end} of ${bug?.path}.`}>
      <div className={s.code} aria-hidden="true">
        {numbered.slice(0, 13).map((row, index) => (
          <span
            className={s.codeRow}
            data-hit={row.n && range && row.n >= range.start && row.n <= range.end ? "" : undefined}
            data-kind={row.kind}
            key={index}
          >
            <i>{row.n ?? ""}</i>
            {row.text.slice(1) || " "}
          </span>
        ))}
      </div>
      <p className={s.tag} aria-hidden="true">
        <i />
        {bug?.path}:{range?.start}-{range?.end}
      </p>
    </div>
  );
}

function GateFigure() {
  return (
    <div className={`${s.figure} ${s.gates}`} role="img" aria-label="A patch passes three gates: apply, tests, validators.">
      <div className={s.rail} aria-hidden="true">
        <span className={s.patch} />
        {["apply", "tests", "validators"].map((gate) => (
          <span className={s.gate} key={gate}>
            <b />
            {gate}
          </span>
        ))}
      </div>
    </div>
  );
}

function EvidenceFigure() {
  const reference = evidence.reviewers.find((r) => r.id === "reference-patch") ?? evidence.reviewers[0];
  const rows = [
    ["pack", short(evidence.pack.checksum)],
    ["run.json", short(reference.run_json_sha256)],
    ["patch", short(reference.featured.patch_sha256)],
    ["commit", reference.harness_git_commit ?? "not recorded"],
  ];
  return (
    <div className={`${s.figure} ${s.proof}`} role="img" aria-label="Each run records the pack checksum, the run file hash, the patch hash and the Arena commit.">
      <dl className={s.hashes} aria-hidden="true" data-stagger="">
        {rows.map(([key, value]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

const TILES = [
  {
    key: "detect",
    figure: <DetectFigure />,
    metric: "detection_f_beta",
    title: "Detection",
    text: "Each case is a pull request with a seeded bug. The reviewer sees the diff and a bounded set of files, with no title, severity or ground truth. A finding counts as a detection when it names the right file and matches the bug's concepts. Line accuracy is reported separately.",
    href: "/docs/metrics",
    link: "How detection is scored",
  },
  {
    key: "repair",
    figure: <GateFigure />,
    metric: "validated_case_rate",
    title: "Patch validation",
    text: "The proposed patch is applied to a clean workspace. The case's tests run, then its structural validators. Only a patch that passes all three counts as a repair.",
    href: "/docs/patch-validation",
    link: "How a patch is validated",
  },
  {
    key: "proof",
    figure: <EvidenceFigure />,
    metric: "run_manifest.json",
    title: "Run evidence",
    text: "Every run writes run_manifest.json: Arena version, git commit, pack checksum, reviewer config and timings. A published number can be recomputed from the run's files.",
    href: "/verify",
    link: "Verify this checkout",
  },
];

export function Why() {
  return (
    <section aria-labelledby="why-title" className={`ui-band ${s.root}`} data-nav-theme="light">
      <div className="ui-container">
        <SectionHead eyebrow="What is scored" id="why-title" index="01" title="Detection and repair">
          <p>Detecting the bug and repairing it are scored separately. A finding with no working patch counts as a detection only.</p>
        </SectionHead>

        <div className={s.tiles}>
          {TILES.map((tile, index) => (
            <article className={s.tile} data-delay={index * 110} data-reveal="" key={tile.key}>
              {tile.figure}
              <div className={s.text}>
                <p className={s.metric}>{tile.metric}</p>
                <h3 className="ui-h3">{tile.title}</h3>
                <p>{tile.text}</p>
                <Link className="ui-link" href={tile.href}>
                  {tile.link} <span className="ui-arrow">→</span>
                </Link>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
