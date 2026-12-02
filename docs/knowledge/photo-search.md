# Searching photos by words and by pictures

Background for anyone working on `photosearch/` or tuning photo search. The plan is
[../design/plans/2026-11-07-photo-search.md](../design/plans/2026-11-07-photo-search.md).

## Vectors instead of tags

Nobody tags 50,000 photos. Instead, a model turns each photo into a **vector**: a list of numbers, here 768 or 1152
of them, chosen so that similar pictures get similar vectors. "Similar" is measured by the **cosine** of the angle
between two vectors: 1 for the same direction, around 0 for unrelated. A search turns the query into a vector too and
ranks every photo by cosine. With every vector held in memory this is one matrix product, which takes well under a
second for millions of rows, so no approximate index is needed at this size.

## Two kinds of "similar"

The same word hides two different questions, and no single model answers both well.

- **What is in the picture?** "A dog on a beach", or a photo of a beach that should find other beach photos. Models
  trained on pictures with their captions answer this. **SigLIP 2** (Google, Apache-2.0) has an image tower and a
  text tower that map pictures and sentences into the *same* vector space, so a sentence can be compared with a
  photo directly. It was trained on 109 languages. Its scores can be turned into probabilities with the model's own
  scale and bias (a sigmoid), which is what the chat shows for word searches.
- **Is this the same thing?** The same badge, the same mug, the same face of a building. Caption training does not
  care about that: every red mug is "a red mug". **DINOv2** (Meta, Apache-2.0) learns from pictures alone, by
  matching crops of the same image to each other, and its vectors keep the details that make one object *this*
  object. It has no text tower, so it serves photo queries only. (DINOv3 is better still, but under a custom licence,
  which the stack's open-licence rule excludes.)

## Finding a small object: tiles

A vector of a whole photo is dominated by what fills the frame. A mug on a crowded table barely moves it. So each
photo also gets vectors for **tiles**: squares of a half and a third of the short side, overlapping by half, plus
the whole frame and the largest squares. A square photo gets 35 tiles. The query (usually a photo of just the object)
is compared with every tile, and each photo scores its best tile. That tile's box is also where the details page
points. More, smaller tiles find smaller objects but cost indexing time and memory; `photo_search.tiles` sets the
grids.

Tile vectors add up: 50,000 photos x 35 tiles x 768 numbers. **PCA whitening** squeezes them: it finds the 256
directions that vary most across the collection, rescales them so none dominates, and projects every tile onto them.
That shrinks memory by two thirds and, for retrieval by DINO features, usually improves the ranking. The service fits
it once the index holds 100,000 tiles, and fits it again whenever that number has grown fourfold.

## Proving a crop: local features and RANSAC

Vectors say "looks alike". A cropped copy deserves a stronger answer: "this is literally a piece of that photo".
**SIFT** finds hundreds of distinctive corners and blobs in a picture and describes each with 128 numbers that
survive scaling and rotation. Matching the query's points to a candidate's gives pairs, many of them wrong.
**RANSAC** repeatedly picks four pairs, fits the perspective transform (homography) they imply, and counts how many
other pairs agree. A real crop has a transform that dozens or hundreds of pairs agree with (inliers); a look-alike has
none. Mapping the query's corners through that transform gives the box where the crop sits. This runs only on the
best 30 candidates per search, because each check reads the original photo.

## Indexing cost and the GPU

Per photo, the GPU runs SigLIP once at 384 x 384 pixels and DINOv2 once per tile at 224 x 224. On an RTX 3060 that
is a few photos per second, so 50,000 photos take a few hours; on the CPU it would take days. Hence the hand-off
(owner decision P3): a big backlog waits until chat has been quiet for 10 minutes, unloads the chat model, and gives
the card back the moment chat or ComfyUI wants it. The indexer also caps its own VRAM (`gpu_budget_gb`) so a chat
model that loads in the meantime still fits on the card instead of spilling layers onto the CPU.

Reading is cheap by comparison: each file is read once, hashed (copies are found by hash and linked, not indexed
twice), and JPEGs are decoded at reduced size straight from the compressed data (Pillow's draft mode).

## Keeping it private

- Everything runs on this machine. The models are downloaded once, after a licence check, and the service runs with
  the Hugging Face hub offline.
- The index is as private as the photos: it holds a thumbnail of each. It lives outside every folder agent sessions
  may use, outside the stack's own folders and outside the source checkout.
- Only Open WebUI may search. A key alone cannot ensure that, because Open WebUI stores its settings in a database
  any program the owner runs can read. So the service also asks Windows which process owns the other end of each
  search connection, and accepts only the process listening on Open WebUI's port (and, when the stack started Open
  WebUI, that very process, checked by its start time). On one Windows account this raises the bar; it is not a wall. A
  separate account for agents would be (see [agent-file-isolation.md](agent-file-isolation.md)).
- Chats keep only links that expire after a day. The details page with the path, date and camera is served live by
  the photo service and is never stored in the chat.

## Glossary

- **Embedding / vector:** the list of numbers a model gives a picture or a sentence.
- **Cosine similarity:** how closely two vectors point the same way; 1 is identical.
- **Tile:** a square crop of a photo with its own vector.
- **PCA whitening:** projecting vectors onto their main directions of variation, rescaled to equal weight.
- **SIFT:** scale-invariant feature transform; distinctive points with descriptors that survive resizing and rotation.
- **RANSAC:** random sample consensus; fits a model to data with many wrong matches by voting.
- **Homography:** the perspective transform that maps one flat view onto another.
- **Inlier:** a matched pair of points that agrees with the fitted transform.
