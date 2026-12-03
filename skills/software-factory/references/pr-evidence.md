# Show working behavior in a pull request

Plan what a reviewer should see through the same entry point you verify. Write down the starting state, action and visible result. Reuse the check's setup, data and actions where possible. If you drive the journey separately to record it, check that the recording reaches the same result.

## Choose what to show

| What the reviewer needs to see | Evidence |
| --- | --- |
| A requested recording, a transition, or a sequence such as keyboard navigation, drag and drop or an interactive CLI | Short video of the complete interaction |
| A static result such as a layout fix or an empty state | Screenshot with enough context to locate the change |
| A CLI command, API call or data change whose result is enough to verify it | Actual command and output, response excerpt or resulting artifact |
| An internal change with no visible difference | Verification results that show the behavior it preserves |

Use a before-and-after comparison when seeing the old behavior helps prove the change. Run the same journey with the same inputs on the base and final revisions, using separate checkouts if both builds need to run locally. Label the revisions and confirm each take shows the expected outcome.

## Record and review

1. Use a capture tool suited to the surface. Prefer a hosted recorder when it can run the intended revision and share with the reviewers. For repeatable web steps, reuse a Playwright journey with recording enabled. With a manually created Playwright context, await its close to finish writing the video. For native or cross-app flows, record the relevant window or region. For terminal flows, use a terminal recorder such as VHS to show the real command, output and exit status or resulting file as relevant. [Playwright video guide](https://playwright.dev/docs/videos) · [VHS](https://github.com/charmbracelet/vhs)
2. Capture the final committed revision in a clean run. Use safe fixture data and finish sign-in and setup off camera. Keep the revision, environment, relevant flags or mocks, and the command or steps that reproduce the result with the evidence. Keep raw media outside Git and retain the exported file's digest with the delivery notes.
3. Aim for a clip a reviewer can understand in under a minute. Start close to the first action. Make text, focus and clicks readable at the size they appear in the PR. Keep the result visible long enough to read. Use brief captions or highlights when they help the viewer follow an action, and position them clear of the result. Disclose edits and simulated dependencies that affect interpretation. Keep the sequence and elapsed time intact when they are part of the claim.
4. Watch the exported clip at normal speed before publishing. Check that it shows the action and result, that captions stay legible, and that the frame and audio are safe for the PR audience. Re-record with safe inputs if it exposes credentials or private data. Prefer H.264 MP4 when the forge supports it, and check its file-size limits. [GitHub attachment formats and limits](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/attaching-files)

## Publish and check the PR

Put the observation and tested commit beside an inline player or a link reviewers can open. Use the destination's approved hosting and the PR's visibility. If your GitHub CLI exposes `--attach` and you have push access, add the video at PR creation or attach it to an evidence comment on an existing PR:

```sh
gh pr comment "$pr" --body-file evidence.md --attach evidence.mp4
```

An unreferenced attached video is appended as a player. You can also attach it in the browser or link to an approved artifact with reviewer access. [GitHub CLI attachment guide](https://docs.github.com/en/github-cli/github-cli/attaching-files-with-github-cli)

Read back the remote head and open the evidence from the published PR with the intended audience's access. Check playback and confirm it shows the action and result at that revision. Show the app or command creating a file when that action is the claim. A preview establishes what the renderer produced. Compare file digests only if the host serves the original export. If the head moved, refresh the evidence. When you retain an earlier clip, label its revision and put current verification next to it.

If capture or publication fails, keep the inspected local artifact if one exists. Post the best safe evidence reviewers can use and state the gap. A requested video stays outstanding until reviewers can play it or the requester accepts the fallback.
