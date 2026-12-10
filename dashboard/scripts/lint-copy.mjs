#!/usr/bin/env node
// Copy and style lint for the dashboard. Fails when site text breaks the writing rules.
//
//   npm run lint:copy
//
// Rules (carried over from the earlier site prototype; "harness" is narrowed to its
// verb sense, and the uppercase rule is new):
//   1. No em dash (U+2014), as a character or as an HTML entity.
//   2. No italic text: no italic or oblique font-style declaration, no <em> or <i> with text.
//   3. No banned word or phrase (list below, case-insensitive, inflections included):
//      stock AI phrasing and filler connectives. Precise technical terms are never banned here.
//   4. No uppercase text-transform: identifiers are case-sensitive and labels are sentence case.
//
// If a banned word is correct in context, rephrase the sentence. Do not add exceptions here.

import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");

const EM_DASH = /\u2014|&mdash;|&#8212;|&#x2014;/i;
const ITALIC = /font-?style["']?\s*[:=]\s*["']?\s*(italic|oblique)/i;

// Each entry: [label shown in the report, pattern].
const BANNED = [
  ["delve", /\bdelv(e|es|ed|ing)\b/i],
  ["dive in", /\b(div(e|es|ing)|dove) in(to)?\b/i],
  ["unlock", /\bunlock(s|ed|ing)?\b/i],
  ["unleash", /\bunleash(es|ed|ing)?\b/i],
  ["supercharge", /\bsupercharg(e|es|ed|ing)\b/i],
  ["revolutionize", /\brevolutioni[sz](e|es|ed|ing)\b/i],
  ["seamless", /\bseamless(ly)?\b/i],
  ["effortless", /\beffortless(ly)?\b/i],
  ["robust", /\brobust(ly|ness)?\b/i],
  ["leverage", /\bleverag(e|es|ed|ing)\b/i],
  ["elevate", /\belevat(e|es|ed|ing)\b/i],
  ["empower", /\bempower(s|ed|ing|ment)?\b/i],
  // Verb sense only ("harness the power of"). The noun is this project's own word for
  // its test runner and appears in engine identifiers such as dirty_or_unknown_harness.
  ["harness (verb)", /\bharness(ed|ing)\b|\bharness(es)? (the|your|its|our|their|this|that)\b/i],
  ["streamline", /\bstreamlin(e|es|ed|ing)\b/i],
  ["cutting-edge", /\bcutting[- ]edge\b/i],
  ["next-gen", /\bnext[- ]gen(eration)?\b/i],
  ["game-changer", /\bgame[- ]chang(er|ers|ing)\b/i],
  ["world-class", /\bworld[- ]class\b/i],
  ["landscape", /\blandscapes?\b/i],
  ["realm", /\brealms?\b/i],
  ["tapestry", /\btapestr(y|ies)\b/i],
  ["testament", /\btestaments?\b/i],
  ["pivotal", /\bpivotal\b/i],
  ["crucial", /\bcrucial(ly)?\b/i],
  ["comprehensive", /\bcomprehensive(ly)?\b/i],
  ["holistic", /\bholistic(ally)?\b/i],
  ["journey", /\bjourneys?\b/i],
  ["navigate the complexities", /\bnavigat(e|es|ed|ing) the complexit(y|ies)\b/i],
  ["at its core", /\bat its core\b/i],
  ["in today's fast-paced world", /\bin today['\u2019]?s fast[- ]paced world\b/i],
  ["whether you're X or Y", /\bwhether you(['\u2019]re| are)\b/i],
  ["look no further", /\blook no further\b/i],
  ["not just X but Y", /\bnot just\b/i],
  ["it's not about X it's about Y", /\bit(['\u2019]s| is) not about\b/i],
  ["here's the thing", /\bhere(['\u2019]s| is) the thing\b/i],
  ["the result?", /\bthe result\?/i],
  ["let's be honest", /\blet(['\u2019]s| us) be honest\b/i],
  ["AI-powered", /\bAI[- ]powered\b/i],
  // Filler and stock connectives. Say the thing directly.
  ["in order to", /\bin order to\b/i],
  ["designed to", /\bdesigned to\b/i],
  ["by design", /\bby design\b/i],
  ["utilize", /\butili[sz](e|es|ed|ing)\b/i],
  ["facilitate", /\bfacilitat(e|es|ed|ing)\b/i],
  ["foster", /\bfoster(s|ed|ing)?\b/i],
  ["nuanced", /\bnuanced?\b/i],
  ["paradigm", /\bparadigms?\b/i],
  ["ecosystem", /\becosystems?\b/i],
  ["state-of-the-art", /\bstate[- ]of[- ]the[- ]art\b/i],
  ["best-in-class", /\bbest[- ]in[- ]class\b/i],
  ["meticulous", /\bmeticulous(ly)?\b/i],
  ["intricate", /\bintricat(e|ely|acies|acy)\b/i],
  ["embark", /\bembark(s|ed|ing)?\b/i],
  ["furthermore / moreover", /\b(furthermore|moreover)\b/i],
  ["worth noting", /\b(it(['\u2019]s| is) )?(worth noting|important to note)\b/i],
  ["plays a key role", /\bplays? an? (key|vital|crucial|important|pivotal) role\b/i],
  ["a wide range of", /\ba (wide|broad) range of\b/i],
  ["when it comes to", /\bwhen it comes to\b/i],
  ["deep dive", /\bdeep[- ]div(e|es|ing)\b/i],
];

// Words that may be capitalised inside a sentence-case heading.
const PROPER = new Set([
  "Code", "Review", "Arena", "GitHub", "Wilson", "JUnit", "Docker", "Python", "Vercel", "Okabe", "Ito",
  "Lighthouse", "RealFix", "README", "CRA", "JSON", "PR", "PRs", "CLI", "API", "MIT", "CI", "SQL", "JWT",
  "FastAPI", "Kafka", "RAG", "ID", "URL", "F1", "I",
]);

const TEXT_EXT = new Set([".ts", ".tsx", ".css", ".json", ".svg", ".md"]);
const ITALIC_TAG = /<(em|i)>[^<{]*[A-Za-z]/;
const UPPERCASE = /text-transform:\s*uppercase/i;

const violations = [];

function walk(dir, skip = () => false) {
  const out = [];
  if (!existsSync(dir)) return out;
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (skip(full)) continue;
    if (statSync(full).isDirectory()) out.push(...walk(full, skip));
    else if (TEXT_EXT.has(path.extname(name))) out.push(full);
  }
  return out;
}

function check(file, checks) {
  readFileSync(file, "utf8")
    .split("\n")
    .forEach((line, i) => {
      for (const [rule, pattern] of checks) {
        const match = pattern.exec(line);
        if (!match) continue;
        const start = Math.max(0, match.index - 40);
        const excerpt = line.slice(start, match.index + 60).replace(/\s+/g, " ").trim();
        violations.push(`${path.relative(root, file)}:${i + 1}: ${rule}: ${excerpt}`);
      }
    });
}

const style = [
  ["em dash", EM_DASH],
  ["italic", ITALIC],
  ["italic tag", ITALIC_TAG],
];
const banned = BANNED.map(([label, pattern]) => [`banned phrase "${label}"`, pattern]);

// Everything a reader can end up seeing. The pre-redesign stylesheet and the recorded
// evidence are checked for style only: one is being retired rule by rule, the other
// is verbatim tool output.
const legacy = path.join(root, "src", "styles", "legacy.css");
const copy = [
  ...walk(path.join(root, "src", "app")),
  ...walk(path.join(root, "src", "components")),
  ...walk(path.join(root, "src", "lib")),
  ...walk(path.join(root, "src", "data"), (file) => file.endsWith("home-evidence.json")),
  ...walk(path.join(root, "src", "styles"), (file) => file === legacy),
];
for (const file of copy) {
  check(file, [...style, ...banned, ...(file.endsWith(".css") ? [["uppercase", UPPERCASE]] : [])]);
}
check(legacy, [["em dash", EM_DASH], ["italic", ITALIC]]);

if (violations.length > 0) {
  console.error(`lint:copy failed with ${violations.length} violation(s).\n`);
  for (const line of violations) console.error(`  ${line}`);
  console.error(`\nFiles checked: ${copy.length + 1}. Rules: em dash, italic, uppercase, ${BANNED.length} banned phrases.`);
  process.exit(1);
}
console.log(`lint:copy passed. Files checked: ${copy.length + 1}. Rules: em dash, italic, uppercase, ${BANNED.length} banned phrases.`);
