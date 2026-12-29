# ADR-0089: Exclude only matched hidden regions from feed text

Status: ACCEPTED for the RSS/Atom extraction profile. Date: 2026-12-29.

## Context and alternatives

The resolved feedparser 6.0.14 sanitizer strips `template`, `iframe` and `object`
tags while retaining their contents. The later shared HTML text normalizer
cannot recognize those regions. Synthetic old-child controls retain the hidden
identifier inside each balanced region. This is an extraction-policy gap, not
evidence that the identifier is true or that a browser would display it.

| Alternative | Decision |
| --- | --- |
| Keep all contents as evidence | Rejected for these three complete regions: it disagrees with the intended feed text profile |
| Preserve the tags and reuse the shared hidden counter | Rejected: an unclosed opener could suppress the remainder of the field |
| Replace sanitization or shared/static HTML extraction | Rejected: broader than this feed-only correction |
| Pair target tokens, remove only matched original spans, then normalize once | Selected: explicit malformed recovery and unchanged ordinary normalization |

## Decision

1. Retain the three target elements through the existing sanitizer, alongside
   the block elements already preserved. Do not fetch, render or follow anything
   named by these elements. Existing script/style sanitization stays in place.
2. The feed-only helper pairs actual target tokens in strict nesting order.
   A matched pair excludes its entire region; nested matched pairs are excluded
   too. No separator is invented, preserving the existing inline joining rule.
   Self-closed target tags are empty. This is a fragment policy, not HTML browser
   tree repair or a CSS/layout/visibility calculation.
3. Strip unmatched complete target tags while retaining their contents. An
   unclosed opener does not hide the rest of the field. A mismatched target end
   cancels all currently open target candidates; their text remains. Previously
   completed inner regions stay excluded. For example,
   `<template>A<object>B</template>C</object>` retains `ABC`, while
   `<template>A<object>B</object>C` retains `AC`.
4. Comments and attribute values cannot create target tokens. Entity-escaped
   markup is literal data. Untouched source spans reach the existing `html_text`
   once, without reserializing references or changing their spelling rules.
   Incomplete tokens and non-target raw-text elements retain the pre-existing
   normalizer behavior; this is not a general malformed-HTML repair engine.
5. Python's current `HTMLParser` treats `iframe` as raw text. Only this helper's
   target-token pass excludes the policy tags from that CDATA set, so nested and
   unclosed targets follow the rule above. Shared `html_text`, the static page
   parser and their raw-text behavior remain unchanged. Qualify actual parser
   children on both supported LTS Python versions because these tokenizer rules
   differ across standard-library versions.
6. Original-span tracking and nested-span compaction avoid repeated copying of
   field contents. The existing feed byte, entry, output, address-space, CPU and
   parent deadline limits remain. A limit refusal is not successful extraction.
7. Apply the same rule to the title, first content value and summary fallback.
   Existing missing-field, headline fallback, identity, duplicate and date rules
   still apply after extraction. No source text becomes a trusted instruction.

## Identity, upgrade and rollback

The feed label becomes `feedparser-html/4`; the adapter stays `rss-atom/1`.
Keep `feedparser-html/3` and `/2` as reviewed previous labels only when admitted
title, text and publication date are identical. Changed fields create a new
immutable version and job; unchanged heads keep their earlier label. There is
no `/1` compatibility inference. The static label stays `static-html/2`.

The label changes the feed resource identity without changing its tuple encoding.
On the next enabled collection, existing state resets validators, raw pointer,
failure/due state and API continuation fields; last success is cleared. A full
response is required. An unsolicited 304 after reset refuses. A later valid 304
validates and references the current raw object and does not reparse or reversion
it. Raw fetched evidence is immutable; its hash, old snapshots and run history
are not rewritten by the new policy.

Follow the [extractor upgrade procedure](../scheduled-acquisition.md#upgrade-to-new-extractor-labels).
The reset can discard a reserved publisher wait, so honor any outstanding delay
before starting the new collector. Requalify assertions and rebuild derived
retrieval as needed for changed document heads. Sources no longer publishing an
item do not have that item re-extracted automatically.

Code rollback selects the old label and resets resource state again. It can
create another version restoring earlier extracted content. It does not erase
raw objects, snapshots, failed or accepted runs, queued jobs, assertions or later
effects. Reconcile those effects; do not delete history or relabel old evidence.
No SQL, grant, dependency, CI, service or operational deployment changes follow.

## Verification boundary

Use the real sanitizer and isolated child for balanced/nested, crossed, unclosed
and self-closed regions, comments/attributes, literal references, field fallback,
identifiers, ordinary inline/block text and bounded nesting/byte controls.
Compare ordinary-field outputs with the prior extraction, including unterminated
references. Native collection tests separately cover label/resource reset,
version/head reuse, immutable prior evidence and the full-response/304 boundary.
Source controls are not installed-wheel, live-provider, browser or operational
service acceptance. STATUS records only completed checks at their named inputs.
