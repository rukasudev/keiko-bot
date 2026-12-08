# Working process

How a change moves from a branch to a release. Local work is free; what reaches GitHub
or a real database waits for the maintainer. Each rule says why it exists.

## Where the work happens

1. Every implementation starts in its own git worktree and branch, never in the main
   working tree. Why: the maintainer keeps other work in progress in parallel trees,
   and one tree per change keeps each diff clean.
2. Work meant to outlive a session (a brief for another agent, a PR text, a prototype,
   a generator, a report) is written in the checkout, in a worktree or an untracked
   folder, never in a temporary directory. Why: temporary directories are wiped when a
   session restarts.
3. Independent work runs in parallel: while one package builds, the reviews of what is
   done, the prints and every package that waits on nothing start at once, and
   anything that writes gets its own worktree. One open question never blocks work that
   does not depend on it. Why: waiting on one package at a time made every round slow.
4. Docker commands always name the context, `docker --context colima ...`; never change
   the active context, never touch the containers named `mongo-server` or
   `redis-server`, and run the tests that need a real Mongo on a throwaway replica set
   (CLAUDE.md, "The gate"). Why: other sessions switch the active context, and those two
   containers hold the local bot's data.
5. The project's database tools: `mongodb` is the local development database and the
   default; `mongodb-prod` is used only when the maintainer names production
   explicitly. Reads run freely on either; every write (insert, update, delete, drop,
   index, rename) is shown first, with the database, the collection, the filter, the
   change and how many documents it touches, and runs only after the maintainer's OK.
   Why: a database write cannot be undone, and with two databases in one session the
   choice must never be implicit.

## Decisions

6. An idea raised while reviewing a plan is discussed first. "I like it" is an
   opinion, not a decision: a plan or a roadmap gains a step only on an explicit
   go-ahead, and until then the idea stays an open question. Why: editing the plan in
   the middle of a discussion mixes hypotheses with decisions.
7. "Adjust X" means the change is made locally and noted for the next wave of PRs,
   never a new PR of its own. Why: the maintainer reviews PRs in waves, and a loose PR
   breaks that rhythm.
8. "Implement to the end" lifts the plan's intermediate "show me and wait" steps: build
   every slice, merge locally, run the gate, publish the pages and leave a short test
   guide. A choice left open takes the proposed, reversible default and stays listed as
   an open question. Push, PR and every GitHub write still wait. Why: the maintainer
   asks for it to find the work ready to test.
9. A finding of an automated critic on a screen the maintainer already approved goes to
   the maintainer as a question, never into the code; a rule taken from the
   maintainer's marks is kept to the case marked. Why: generalized fixes undid screens
   that had been approved.

## Review rounds

10. While a PR is tested round by round, a small change (made directly, without an
    agent) and the preview of its new screens take minutes: no gate, no golden re-record, no `docs/ux-changes.md` row and
    no commit per item during a round. Once, before the PR: the regression test of
    every behaviour change of the rounds (`.claude/rules/bug-fix-protocol.md`), the
    whole gate, the goldens re-recorded after reading every diff, the ux-changes rows.
    Why: a gate per item made each round take half an hour.
11. Each round gets a new review page that starts empty: the before is the previous
    round, the after is the new one, only what changed is shown, each item with the
    mark the maintainer left on it last round, and the previous page stays as it was.
    Why: republishing over the old page kept old marks attached to new items.
12. Every screen print has a title (which screen, which situation) and the before
    beside the after. The before comes from today's Keiko (the golden transcripts or
    the payload the code builds), never from memory; a screen that does not exist yet
    says so. A page of prints uses compressed images, at most 1600 px wide. Why: a print
    without its before cannot be judged, and heavy pages did not load.
13. No visual reaches the maintainer unseen: every image and page is looked at
    rendered, each one, and a separate critic pass hunts the small errors (a duplicated
    emoji, a gap between a picture and its button, too many emoji) before it is shown.
    A mock of a Keiko screen is a real Discord render of its payload (Components V2),
    never a hand-made HTML imitation, and options come with their honest trade-offs,
    never one marked recommended without being seen. Why: mocks nobody had looked at, and generic
    imitations, were judged unusable.
14. New copy goes through `.claude/skills/keiko-writing-style/SKILL.md` before any print
    of it is made, and is compared with the length and warmth of today's text. Why:
    mock texts Keiko would not say cost a round.

## Commits, pull requests and merges

15. A local commit or merge on a working branch never needs the maintainer's OK; a
    push, a PR, a merge on GitHub and every other GitHub write always do. Why: local
    history is reversible, and what reaches GitHub is the maintainer's to decide.
16. A PR carries 3 to 5 commits, each a theme. Before the first push the branch is
    rebuilt from its base into those commits (apply the final diff by groups of
    paths), the tree is checked identical to the tip, and the gate runs again on the
    new tip; a force-push after the PR is open needs the maintainer's OK. Why: package
    merges and fix-ups make a history nobody can review.
17. A PR description is in English and broad: a summary paragraph, numbered
    "What / Why / Consequence" blocks, "How to test it by hand" and "Not in this PR".
    It carries no numbers or private details of the local rounds (round counts, dates,
    test or golden counts, ux ids, links to work pages) and no AI attribution. Why: the
    description is written for any reader of the repository.
18. A step only the maintainer can do (a secret in the parameter store, a Discord
    permission, an outside app's setting, a DNS record) is listed for the maintainer
    in the PR description, with when it must happen (before the deploy, at the deploy,
    after it) and its source. Why: manual steps scattered across plans get lost on the
    day of the release.
19. Before a PR is called ready to merge, its GitHub checks have finished
    (`gh pr checks <n>`) and both jobs, `check` and `mongo`, are green; after a merge,
    the base branch's run is read too. Why: the `mongo` job runs the tests that skip
    locally without a real replica set, and a PR once merged with it red left the
    release branch red.
20. Before a PR is proposed or opened, its branch passes two reviews against its base:
    `.claude/skills/keiko-architecture-review/SKILL.md` in branch mode, with the tests
    that skill runs, and a review of every user-facing string the branch adds or
    changes against `.claude/skills/keiko-writing-style/SKILL.md`, both locales. Every
    Blocking and Important finding is fixed, or declined by the maintainer, and the gate
    runs again before the PR is offered. Why: the gate proves the code runs, not that it
    follows the architecture and Keiko's voice; three PRs once reached the PR step
    without either review.
