# Share reviewed wiki knowledge

[All guides](README.md) · [Bring in one section](#bring-in-one-section) · [Propose an edit](#edit-together) · [Supported sources](#supported-sources)

The team keeps its existing Markdown wiki, page owners and review process. MedinaStation gives each agent access to published excerpts with a source and revision. A teammate can propose an update, the package owner decides what to publish to the station, and the wiki maintainers decide what belongs upstream.

Run these commands from the MedinaStation checkout on a Mac or Linux workstation with an enrolled profile. Choose a **team** wiki checkout whose audience permits sharing the selected text across the station. The example uses fictional names. Set `MEDINA_WIKI` or pass `--root PATH` on each wiki command.

## Bring in one section

```sh
export MEDINA_WIKI="$HOME/team-wiki"
page=pages/tools/release.md
agent=docs/alex/writer
./medina remote --as "$agent" wiki preview "$page" --section Review
```

Preview stays local. Review the exact body, relative source, agent and section hash in a private terminal. Check for sensitive details, including links or comments. To submit the draft, use the `confirm` value from the preview with the same options.

```sh
./medina remote --as "$agent" wiki propose "$page" --section Review --confirm PREVIEW_DIGEST
```

The client re-reads the page and rejects any change to the reviewed proposal. The digest guards against accidental changes. It does not replace sign-in or owner approval. The host receives the chosen section and its citation. File paths stay relative, and the client never uploads the checkout, front matter or surrounding sections.

The owner checks the text, audience, citation and hashes first. Use the returned ID and revision. Run the publication command only after approval.

```sh
package=PACKAGE_UUID
revision=1
./medina remote --as "$agent" kb draft "$package" "$revision"
./medina remote --as "$agent" kb publish "$package" "$revision" --ttl-days 7
```

After publication, authorized teammates can find the package and compare it with their own checkout.

```sh
./medina remote --as "$agent" kb find Review
./medina remote --as "$agent" wiki status "$package"
```

| Status | Meaning |
|---|---|
| `current` | The local section still matches the upstream hash recorded at proposal time. An edited package can have different text. |
| `changed` | The section changed. Compare it with the approved package and prepare a fresh proposal. |
| `missing` | The page or heading moved or disappeared. Select the current source before proposing again. |
| `matches_package` | The wiki now contains the proposed revision. Refresh the citation by submitting the current section. |
| `unlinked` | This package has no wiki citation. A maintainer can stage it as a new page proposal. |

Status compares **local** text. Update the checkout through the team’s normal workflow first. The station cannot detect upstream changes, edits or access revocations on its own. Withdraw stale or restricted publications promptly.

## Edit together

Sam has a clearer checklist for the same page and writes the replacement section in a local file. Sam can propose it against the published revision, even though Alex owns the package.

```sh
agent=schema/sam/reviewer
revision=1
./medina remote --as "$agent" wiki preview "$page" --section Review \
  --id "$package" --base "$revision" --replacement < revised-section.md
./medina remote --as "$agent" wiki propose "$page" --section Review \
  --id "$package" --base "$revision" --replacement --confirm PREVIEW_DIGEST < revised-section.md
```

Both the replacement and the original section hash are part of Sam’s preview. Alex uses `kb review` and `kb draft` to check Sam’s proposal, then publishes the exact new revision if approved. To refresh a citation from an already edited wiki, omit `--replacement` and the input redirect from both commands.

After publication, use the approved revision number from Alex. Check its status against the latest local checkout, then stage it for the wiki maintainers.

```sh
stage=$(mktemp -d)
revision=2
./medina remote --as "$agent" wiki status "$package" --revision "$revision"
./medina remote --as "$agent" wiki export "$package" --revision "$revision" --out "$stage"
```

Both commands reject a newer publication when you specify `--revision`. Omit it to select the latest publication each time. Export checks the source and writes a private file outside the wiki. It links the finished proposal into place without overwriting anything. Use a local staging directory that supports hard links.

A maintainer checks the package ID, revision and hashes, reviews the text and audience, then follows the normal wiki merge, index and search-refresh process. Recheck the pinned revision just before merging. Local exports survive subsequent withdrawal, so handle and delete them according to the team's retention rules.

## Supported sources

- A regular UTF-8 Markdown file of at most 1 MiB beneath `pages/`. Wiki paths cannot traverse symlinks or use parent directories. The client never scans the wiki or follows links.
- Select one unique `#` through `######` heading by its exact text. Selection ends before the next heading of any level. The bridge skips headings inside comments and fenced code, and preserves code blocks. It rejects HTML comments outside fenced code in the selected text and ambiguous underlined headings. Use `#` headings and leave a blank line before horizontal rules. Check nested Markdown manually.
- A section holds at most 6,000 characters and 12,000 UTF-8 bytes. The SHA-256 digest covers its text with LF line endings and surrounding newlines removed. A heading can use up to 140 characters. The full `wiki:pages/path.md#Heading` citation can use up to 250.
- Each station should use one agreed wiki checkout layout. The citation is an owner-reviewed source claim. Compare hashes locally to verify it. MedinaStation never fetches from Git, pushes updates or synchronizes wiki permissions.
