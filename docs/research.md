# Research register

These are leads, not approved datasets. No external corpus or bulk third-party dictionary text is bundled. Selected headwords and independently paraphrased senses are documented in the local evidence pack. Review licensing, data access, attribution, personal data, terms on model training and redistribution before ingesting. Record exact versions, URLs and evidence for every approved item.

| Resource | Purpose |
|---|---|
| [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) | Primary causal model for the first GPU trial. |
| [Qwen3.5-2B](https://huggingface.co/Qwen/Qwen3.5-2B) | Smaller multimodal comparator; current text-only loader deliberately blocks it pending separate BF16/runtime qualification. |
| [SmolLM3-3B](https://huggingface.co/HuggingFaceTB/SmolLM3-3B) | Alternative architecture. |
| [FLAN-T5 Base](https://huggingface.co/google/flan-t5-base) | Small encoder-decoder comparator; separate SFT/inference path implemented in M4, hardware/quality not qualified. |
| [PEFT](https://huggingface.co/docs/peft/) / [TRL SFT](https://huggingface.co/docs/trl/sft_trainer) | Parameter-efficient and completion-only training. |
| [TRL DPO](https://huggingface.co/docs/trl/dpo_trainer) | Preference optimization after SFT. |
| [FlowProviders source](https://github.com/kieransimkin/FlowProviders) | Universal provider interface; inspected README and native provider guide for v0.2 design. |
| [Green's Dictionary of Slang](https://greensdictofslang.com/) | Historical attestation and register research. |
| [English Dialect Dictionary Online](https://eddonline-proj.uibk.ac.at/) | Historical dialect evidence. |
| [British National Corpus 2014](https://www.lancaster.ac.uk/bnc2014/) | Contemporary British spoken language. |
| [Old Bailey Online](https://www.oldbaileyonline.org/) | Historical speech-related evidence, with transcription biases. |
| [Dictionaries of the Scots Language](https://dsl.ac.uk/) | Historical and contemporary Scots. |
| [Project Gutenberg](https://www.gutenberg.org/) | Public-domain literary texts, subject to edition/jurisdiction verification. |
| [Kaikki](https://kaikki.org/) | Machine-readable Wiktionary-derived lexical data, verify licence and provenance. |
| [Humicroedit](https://aclanthology.org/N19-1012/) | Research into humorous edits and humour ratings. |

Further research: Helsinki Corpus, Liverpool English Dictionary, regional corpora and oral histories, historical slang/cant dictionaries, and native-speaker elicitation. Use multiple sources to establish time and place; do not scrape restricted content. The M2/M6 lexicon includes dated edition observations and illustrative or invented suggestions with null first/last attestation dates. Strict retrieval only supplies matching dated observations; there is no claim that the resulting model is historically authentic. See [regional language](regional-language.md).

M4: see [model training](model-training.md) for the DPO objective, source-disjoint benchmark and PEFT export; these are implementation foundations, not measured model rankings.

M6 consulted the original 1811 [Grose](https://www.gutenberg.org/ebooks/5402)
and 1860 second edition of [Hotten](https://www.gutenberg.org/cache/epub/47018/pg47018-images.html);
only selected headwords and independently paraphrased senses are bundled.
The source registry distinguishes public-domain originals from reference-only material.
