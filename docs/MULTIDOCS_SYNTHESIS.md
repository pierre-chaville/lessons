# Multi-document synthesis

## 1. Context and goal

From a set of lessons (e.g. around 50 lessons on Pourim, 15 to 20 pages each), generate a structured synthesis of 30 to 50 pages, organized in chapters. A prototype exists in another repo: it works from markdown extracts of the lessons and generates HTML files to review each step. The goal is to integrate it in the Torah app in a robust way.

Each claim of the synthesis carries citation references to the lessons, for example:

> La *berakhah* (bénédiction) est donc bien davantage qu’un avantage personnel : elle transmet l’héritage des ancêtres à Israël. Le rav rapporte le Gaon de Vilna, pour qui les biens reçus et à recevoir par le peuple, dans ce monde et dans le monde à venir, sont un héritage lié aux bénédictions d’Yitz’haq. Sans elles, la chaîne de transmission aurait conduit d’Avraham à Yitz’haq puis à Essav, et Israël n’aurait pas reçu cet héritage **[6]** **[7]**. Pourim rend cette légitimité de nouveau visible : le rav y voit la confirmation que Ya’aqov était bien l’héritier auquel revenaient la *bekhorah* et les bénédictions **[8]** **[3]**. Le statut de premier-né engage aussi une responsabilité : selon l’explication du Maharal rapportée par le rav, accepter la Torah revient à accepter le rôle du premier-né, chargé d’accueillir l’enseignement de HaShem et de le transmettre aux nations **[1]**.

## 2. Decisions

| Topic | Decision |
|---|---|
| Object | Reuse booklets, with a type: `collection` (lessons only) or `synthesis` |
| Readers | Can read a synthesis once its booklet is `ready`, in a read-only view |
| Generation | Publishers and admins only |
| Ideas | Read-only; re-extract if the result is poor |
| Lessons not validated | Warning at generation, not blocking. The `ready` status still requires all included lessons to be validated (existing rule) |
| Interface | A "Synthesis" tab in the booklet; modals only for launch options |

## 3. Pipeline

1\. extract ideas per lesson → 2. group similar ideas → 3. create a plan from the groups → 4. write each group from the paragraphs of its ideas

Each step has its own prompt and model preset. Steps 2 and 3 need a powerful model; steps 1 and 4 can use a less powerful one, like gpt 6 luna.

Every LLM output is validated in code before it is saved. Prototype schemas and prompts are in the appendix.

### Step 1: ideas of a lesson

10 to 20 ideas per lesson, organized in 3 to 6 parts, with the central question and the main thread of the lesson. Example:

| Idea # | Title | Idea type | Summary | Paragraph IDs |
| --- | --- | --- | --- | --- |
| **Part 1:** Le statut hybride de la Megillat Esther | | | | |
| 1 | La promesse de la permanence de Pourim | recit | Le verset final cité de la Megillah annonce que les jours de Pourim et leur souvenir ne disparaîtront pas parmi les Juifs et leurs descendants. | P001 |
| 2 | La Megillah est canonique, mais son écriture n’a pas de qedoushah | definition_conceptuelle | Selon Shmuel, la Megillat Esther fait partie du canon biblique sans que son écriture possède la sainteté attachée aux autres textes du canon. Le cours illustre cette différence par les lois de Toumah et de Taharah : toucher la Megillah ne rendait pas les mains impures. | P002, P003 |

This is also useful outside a synthesis: it gives a structured summary of the lesson, in addition to the existing written summary.

- **Input:** the edited version of the lesson. A lesson without one cannot be processed.
- **Paragraph copy:** paragraph IDs are positions in the edited text, so they shift when it is edited. Each extraction stores its own numbered copy of the paragraphs, and citations always refer to this copy.
- **Headings** are sent to the LLM as context, but cannot be cited.
- **Hebrew display:** ideas written in the Hebrew alphabet follow the user's Hebrew display settings, even when the edited text is transliterated.
- **Outdated ideas:** when the edited text no longer matches the copy, show "ideas out of date" and offer to re-extract.
- **Re-extraction** creates a new current extraction. The old one is kept while a synthesis uses it.
- **Validation:** paragraph IDs exist, part indexes exist, idea types are in the configured list, and the verbatim is found in the cited paragraphs (tolerant comparison). An idea whose verbatim is not found is kept and flagged.

### Step 2: groups

- **Number of groups:** computed from the target length and the number of ideas, not fixed at 30 to 50. At 300 to 500 words per group, 30 to 50 groups give 9,000 to 25,000 words, which is too many groups for a small set of lessons. The user can adjust the range at launch.
- **Angle:** optional text giving the orientation of the synthesis (`goal_line` in the prototype).
- **One group per idea.** 50 lessons give about 750 to 1,000 ideas, so some will be forgotten or duplicated by the LLM.
- **Validation:** unknown IDs are removed and duplicates keep their first group. Missing ideas are sent to one repair call; those still missing are listed as "unassigned".

### Step 3: plan

- The synthesis has chapters; each chapter has sections; **each section is one group**.
- **Validation:** every group appears exactly once. After one repair call, groups still missing are listed as "not in the plan".
- The user can then rename chapters and sections, reorder them, and move a section to another chapter.

### Step 4: writing

- One LLM call per section, run in parallel, 300 to 500 words each.
- **Input:** the plan, the paragraphs cited by the ideas of the section, and the titles and summaries of the neighbouring sections, to reduce repetition.
- **Citations** are stored as stable references (lesson, extraction, paragraph). The numbers `[1]`, `[2]` are computed at display and export, so they follow the order of the plan.
- **Validation:** references that were not in the input are removed and flagged; paragraphs without any citation are flagged. `used_paragraph_refs` is not needed: references are read from the text.
- **Hebrew mode:** there is no setting. Terms written in the Hebrew alphabet are found in the generated text and displayed in the user's mode, as for the ideas. Lessons with different Hebrew modes can be mixed in the input.
- **Stored form:** citations are written `[E12:P003]` in the text: extraction 12, paragraph 3.

### Running steps again

- Re-running step 2 or 3 creates a new synthesis version from the previous steps. The first plan completes the version created by the grouping. The previous version, with its manual edits, is kept and can be made current again.
- Step 4 can be run again for one section. A warning is shown if the section was edited by hand.
- Writing everything again creates a new version with the same plan. A new plan also starts without text: the previous texts stay in their version.
- Each section is saved as soon as it is written. After a failure or a worker restart, relaunching writes only the missing sections.

## 4. Permissions

Booklets are not in the `AGENTS.md` matrix today. Add these rows there **before writing code**; the other booklet rows describe the current behaviour of the code.

| Resource | Action | reader | editor | publisher | admin |
|---|---|---|---|---|---|
| **Booklets** | read | ❌ | ✅ | ✅ | ✅ |
| | create / update | ❌ | ✅ | ✅ | ✅ |
| | change status | ❌ | ❌ | ✅ | ✅ |
| | archive / delete | ❌ | ❌ | ❌ | ✅ |
| **Syntheses** | read | ✅ (`ready` only) | ✅ | ✅ | ✅ |
| | generate (steps 2 to 4) | ❌ | ❌ | ✅ | ✅ |
| | update (plan and text) | ❌ | ✅ | ✅ | ✅ |

- **Ideas** follow existing rules. Reading them is a lesson read. Extracting them is a task creation, so editors can do it only on lessons they are assigned to.
- Readers use a dedicated endpoint that returns only `ready` syntheses, with their cited paragraphs. It gives no access to the rest of the booklet.
- `POST /tasks` skips the assignment check when there is no `lesson_id`. It must reject synthesis task types, which are created only by the booklet endpoints.

## 5. Data model

| Table | Content |
|---|---|
| `lesson_idea_extraction` | lesson, numbered paragraph copy, hash of the source text, central question, main thread, parts, Hebrew mode, prompt and model used, `is_current` |
| `lesson_idea` | extraction, position, part, title, type, summary, paragraph IDs, verbatim, `verbatim_found` |
| `booklet_synthesis` | booklet, version number, title, angle, target length, extractions used, prompts and models used, `revision` (detects concurrent edits), `is_current`. A version without chapters has no plan yet |
| `synthesis_chapter` | synthesis, position, title, summary |
| `synthesis_section` | synthesis, chapter (empty before step 3), position, title, summary, idea IDs. Text: content (empty until written), `content_revision`, `is_edited`, `content_report` (references removed, paragraphs without citation) |

`booklet` gets a `booklet_type` column, `collection` by default. A collection can be turned into a synthesis. The existing booklet "chapter" items are not reused: they organize the list of lessons.

## 6. Tasks

| Task | Scope | Created from |
|---|---|---|
| `ideas` | one lesson | lesson page, or in bulk from the booklet |
| `synthesis_group` | booklet | Synthesis tab |
| `synthesis_plan` | booklet | Synthesis tab |
| `synthesis_write` | booklet, or one section | Synthesis tab |

All of them report token usage and estimated cost like the existing LLM tasks. The booklet queue runs one task at a time, so 50 extractions run one after another and block the other booklet tasks. Accept this at first, and measure it in phase 1.

## 7. Interface

- **Lesson page:** "Ideas" tab between Summary and Edition, read-only: main thread, central question, then ideas by part, with their type and links to the paragraphs.
- **Booklet page:** "Synthesis" tab showing:
  - the state of each step, and the lessons with missing or outdated ideas, or not validated;
  - the groups, the unassigned ideas, and the editable plan;
  - the text by chapter, with section editing and regeneration;
  - for each citation, a popover with the lesson, the paragraph and a link to the lesson.
- **Reader view:** list of `ready` syntheses and a read-only page with the text and the citations.
- **Preferences:**
  - "Ideas" tab: multiple prompts, and the list of idea types (name, description, summary size);
  - "Synthesis" tab: prompt, model preset and max tokens for grouping, plan and (phase 3) writing, plus the default target length.
- **Export:** Markdown, Word and PDF, with numbered references and a list of sources at the end, optionally with the text of the cited paragraphs. Readers can export the syntheses that they can read.

The synthesis (plan and text) is locked when the booklet is `ready` or `archived`, like its composition.

## 8. Implementation plan

Each phase includes tests with mocked LLM calls and fr/en translations. New screens are separate components: `LessonDetail.vue`, `BookletDetail.vue` and `Preferences.vue` are already too large.

### Phase 1: lesson ideas

1. Update the permission matrix in `AGENTS.md` and `usePermissions.ts`.
2. Add the two idea tables (model, Alembic migration, startup migration in `core/database.py` if needed).
3. Move the structured output helper of `services/glossary_completion.py` to shared code, and detect truncated outputs.
4. Add the `ideas` config section, with its defaults and normalization.
5. Add the extraction service with its validation, the `ideas` worker task, and the read endpoint.
6. Add the Preferences tab, the lesson tab, and the launch options in the lesson and booklet process modals.

**Checkpoint:** run it on 5 to 10 Pourim lessons, compare with the prototype, and measure duration and cost.

### Phase 2: grouping and plan

1. Add `booklet_type` and the synthesis tables.
2. Add the `synthesis` config section and its Preferences tab.
3. Add the `synthesis_group` and `synthesis_plan` services, tasks and endpoints, with validation and repair call.
4. Add the Synthesis tab: state of the ideas, groups, unassigned ideas, editable plan, versions.

**Checkpoint:** review the groups and the plan on the full Pourim set before writing.

### Phase 3: writing and reading

1. Add the `synthesis_write` service and task: parallel sections, saved one by one, resumable.
2. Parse, validate and number the citations.
3. Add section editing, single-section regeneration, and the citation popover.
4. Add the reader endpoint and the reader view.

### Phase 4: export and quality

1. Export to Markdown, Word and PDF. The Word converter only handles bold and italic inline, so start with numbered endnotes.
2. Lock the synthesis in `ready` and `archived`, and update the help pages.
3. Adapt the `faithfulness` metric of the bench to sections: a valid reference does not prove that the claim is supported. Done in `bench/synthesis.py`, which reads the Markdown export with the cited paragraphs.

## Appendix: prototype schemas and prompts

Starting point for the implementation. Section 3 takes precedence where they differ.

### Step 1: extraction

```python
class Idea(BaseModel):
    title: str = Field(..., description="Short idea title")
    idea_type: str = Field(..., description="Idea type from the provided list")
    part_index: int = Field(..., description="Index of the part where this idea belongs")
    summary: str = Field(..., description="Concise explanation of the idea")
    paragraph_ids: list[str] = Field(
        ...,
        description="List of paragraph IDs that support this idea, e.g. P001, P002",
    )
    representative_verbatim: str = Field(
        ...,
        description="A short direct quote from the lesson that represents this idea",
    )

class Part(BaseModel):
    part_index: int = Field(..., description="Indice 1-based of the part")
    title: str = Field(..., description="Title of this lesson part or chapter")

class LessonExtraction(BaseModel):
    question_centrale: Optional[str] = Field(
        default=None,
        description="Central question of the lesson, whether explicitly or implicitly stated",
    )
    fil_conducteur: str = Field(
        ...,
        description="Main thread of the lesson in 4 to 6 sentences",
    )
    parts: list[Part] = Field(
        ...,
        description="3 to 6 sections of the lesson, in the order in which they are presented",
    )
    ideas: list[Idea] = Field(..., description="Ideas extracted from the transcript")
```

The extraction prompt and the 14 idea types of the prototype are the defaults in `backend/app/config/defaults.py` (`DEFAULT_IDEAS_PROMPT`, `DEFAULT_IDEA_TYPES`). Both are configurable in Preferences.

### Step 2: grouping

```python
class IdeaGroup(BaseModel):
    title: str = Field(..., description="Title of the group of ideas")
    summary: str = Field(..., description="Summary of the common theme of the group")
    idea_ids: list[int] = Field(
        ...,
        description="List of numeric identifiers of the ideas belonging to this group",
    )

class GroupedIdeasResult(BaseModel):
    groups: list[IdeaGroup] = Field(..., description="List of idea groups")
```

```python
system_prompt = (
    "Tu es un expert en structuration thématique de cours de Torah. "
    "Tu dois regrouper des idées provenant de plusieurs cours en thèmes cohérents. "
    "Réponds en français, sans inventer."
)
user_prompt = (
    "Tu reçois un catalogue d'idées. "
    "Chaque idée possède un identifiant numérique unique 'idea_id'.\n"
    f"{goal_line}"
    f"Contraintes:\n"
    f"- Créer entre {min_groups} et {max_groups} groupes.\n"
    "- Chaque groupe doit avoir: title, summary, idea_ids.\n"
    "- Les idea_ids doivent utiliser uniquement les identifiants autorisés.\n"
    "- Le regroupement doit être thématique, cohérent et non redondant.\n"
    "- Privilégier des titres de groupes explicites.\n"
    "- Mettre les idées proches ensemble même si elles viennent de cours différents.\n"
    f"- Identifiants autorisés: {ids_text}\n\n"
    "Catalogue des idées:\n"
    f"{ideas_json}"
)
```

### Step 3: plan

```python
class Chapter(BaseModel):
    title: str = Field(..., description="Title of the chapter")
    summary: str = Field(..., description="Summary of the chapter")
    group_indices: list[int] = Field(
        ...,
        description="List of indexes of the groups belonging to this chapter",
    )

class PlanResult(BaseModel):
    title: str = Field(..., description="Global title of the plan")
    chapters: list[Chapter] = Field(..., description="Chapters of the plan")
```

```python
system_prompt = (
    "Tu es un expert en structuration pédagogique de contenus de Torah. "
    "Ta mission est de créer un plan en chapitres à partir de groupes d'idées existants. "
    "Réponds en français."
)
user_prompt = (
    "Tu reçois une liste de groupes (group_index + titre + résumé).\n"
    f"Crée un plan entre {min_chapters} et {max_chapters} chapitres.\n"
    "Contraintes:\n"
    "- Chaque chapitre doit avoir un titre, un résumé, et une liste group_indices.\n"
    "- Utilise uniquement des group_indices existants.\n"
    "- Évite les redondances inutiles.\n"
    "- Cherche une progression claire des chapitres.\n\n"
    "Groupes source:\n"
    f"{json.dumps(groups_catalog, ensure_ascii=False, indent=2)}"
)
```

### Step 4: writing

```python
class GroupSynthesis(BaseModel):
    group_index: int = Field(..., description="Index of the group in grouped file")
    title: str = Field(..., description="Group title")
    cited_summary: str = Field(
        ...,
        description=(
            "Synthesis paragraph(s) with inline citation references in brackets, "
            "for example [lesson:I003:P012]."
        ),
    )
    used_paragraph_refs: list[str] = Field(
        ...,
        description="List of paragraph refs actually used in cited_summary.",
    )

class GroupSynthesisBatch(BaseModel):
    syntheses: list[GroupSynthesis] = Field(..., description="One synthesis per group")
```

```python
system_prompt = (
    "Tu es un expert en synthèse de cours de Torah. "
    "Tu dois produire une synthèse fidèle et sourcée de chaque groupe. "
    "Réponds en français."
)
user_prompt = (
    "Pour chaque groupe, génère une synthèse citée.\n"
    "Contexte global (plan complet):\n"
    "- Le plan complet est fourni pour situer ce groupe dans le document final.\n"
    "- Utilise-le uniquement comme information de cadrage ; n'invente pas d'éléments absents des paragraphes.\n\n"
    "Contraintes:\n"
    "- Produire une entrée de synthèse par groupe.\n"
    "- cited_summary doit inclure des références entre crochets directement dans le texte.\n"
    "- le cited_summary doit être rédigé en français et rester fidèle le plus possible aux paragraphes fournis: ne rien inventer\n"
    "- Ne pas inclure d'informations qui ne figurent pas dans les paragraphes fournis.\n"
    "- Le résumé doit doit faire entre 300 et 500 mots.\n"
    "- Format des références: [lesson:Ixxx:Pyyy] (ou la valeur exacte de paragraph_ref fournie).\n"
    "- used_paragraph_refs doit lister uniquement des paragraph_ref existants dans les données fournies.\n"
    "- N'invente aucune source.\n\n"
    "Plan complet:\n"
    f"{json.dumps(plan_payload, ensure_ascii=False, indent=2)}\n\n"
    "Données:\n"
    f"{json.dumps(group_contexts, ensure_ascii=False, indent=2)}"
)
```
