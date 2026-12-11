# Paper-to-implementation navigator

Start from a paper and see where its code, models, and data are: the repositories that implement it, the models built from it and their fine-tunes, and the datasets those models use. Each link says how strong its evidence is, and the gaps are listed.

```text
devos trail PAPER_ID [--depth 3] [--limit 100]
devos trail PAPER_ID --confirm REPOSITORY_ID      # mark it as an implementation first
devos discover PAPER_ID [--kind model|dataset|all] [--limit 20] [--import] [--offline]
```

In the web app, open a paper. The **From paper to code** panel groups the trail into Implementations, Models, Datasets, and Missing. Each row has its label, the reason for it, and its evidence with source links. Rows that are only referenced have an **Import** button, and repositories that are not confirmed have **Mark as implementation**. **Find on Hugging Face** runs discovery. Agents use the MCP tool `paper_trail`.

## What is in a trail

- **Hop 1.** Repositories, models, and datasets with an `implements`, `cites`, or `mentions` link to the paper, plus those the paper's own abstract or comment links (`mentions`).
- **Later hops** (up to `--depth`, 1 to 6, default 3). Models fine-tuned from or derived from a hop-1 model (lineage followed in reverse), and datasets that those models declare (`uses_dataset`, followed forward). These rows have no label. They say how they were reached, for example "Fine-tuned from example/research-model."

Only links with an active claim count. The walk shares its depth, item, and cycle limits with `devos impact` (one helper in `traversal.py`). A trail that hits a limit is marked truncated.

## How links are labelled

Labels are worked out each time a trail is read, from the claims on the links. They are never stored, so they change as soon as the evidence does.

| Label | Rule |
|---|---|
| `confirmed` | You added a manual `implements` link (**Mark as implementation**, `--confirm`, or `devos link REPO implements PAPER`), **or** the link is mutual: the paper links the item and the item links the paper. |
| `author_linked` | The paper's abstract or comment links the item, but the item does not link back. Authors usually do this for their own code. |
| `mentioned` | Only the item points at the paper (an arXiv URL in a README, an `arxiv:` tag on a model card). This covers real implementations and pages that only cite the paper. |

The arXiv adapter reads only the Atom abstract and comment, so `author_linked` and mutual links need the code link to be there. Full-text parsing is out of scope. An `author_linked` item that is not imported yet may well link back; import it to find out.

## Missing

- `paper_not_imported`: the paper is only referenced by another item, so its abstract links are unknown.
- `no_implementation`: no repository is in the trail.
- `not_imported`: an item in the trail is known only from a link. Import it to read its own links.
- `no_dataset`: an imported model declares no dataset.
- `truncated`: a limit cut the trail short.

## Discovery on Hugging Face

Most code and model links are not in an arXiv abstract, so a trail built only from the vault can be thin. `devos discover` asks Hugging Face for models and datasets tagged with the paper's arXiv ID:

```text
GET https://huggingface.co/api/models?filter=arxiv:<id>&sort=downloads&limit=<n>
GET https://huggingface.co/api/datasets?filter=arxiv:<id>&sort=downloads&limit=<n>
```

Hugging Face adds the `arxiv:<id>` tag when a card links the paper. The filter was checked against the live API on 2026-12-11. Requests go through the Hugging Face adapter's fetcher, so `HF_TOKEN`, provider pacing, and retained responses apply, and `--offline` reuses the last result. Results are not stored as claims. Each result says whether it is already saved, only referenced, or new. `--import` (or **Import selected** in the web app) enqueues a normal Hugging Face import job. Imported items then join the trail as `mentioned` through their arXiv tag.

Discovery fetches from the network, so it is not offered over MCP, which stays read-only.

## API

- `GET /api/entities/{id}/trail?depth=3&limit=100`
- `POST /api/entities/{id}/discover` with `{"kinds": ["model", "dataset"], "limit": 20, "offline": false}`
- Confirming uses `POST /api/links` with relation `implements`; importing uses `POST /api/jobs`.

## Not in this version

- GitHub code search for implementations. Discovery covers Hugging Face only.
- Papers With Code or Semantic Scholar links.
- Different weights for model-card and README mentions. One rule is kept until real data shows a need.
