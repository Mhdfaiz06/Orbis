"""Curated place details: a 6-stage POI conflation pipeline run on demand for one place.

Design (cite in reports): Low, Tekler and Cheah (2021), "An End-to-End POI Conflation Framework", ISPRS IJGI
10(11):779, stages (1) procurement, (2) schema standardisation, (3) taxonomy mapping, (4) matching, (5) unification,
(6) verification; Piech et al. (2020), "Towards Automatic POI Matching", IJGI 9(5):291, matching features and missing
values; Roumeliotis et al. (2025), zero-shot LLM classification for taxonomy leftovers; Klinkhardt et al. (2021), OSM
tag lists for the bulk baseline. Spec: docs/webapp/6_PLACE_DETAILS_AND_TRAFFIC_PROMPT.md.

Never invents a value: unknown stays None, and every field carries its provenance.
"""
