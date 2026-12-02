# DeepSeek v4.1 Flash : Scaleway (avec cache) contre OVH (sans cache) — 2026-12-02

**Question.** Le cache de prompt de Scaleway compense-t-il son prix d'entrée plus élevé qu'OVH sur des trafics qui réutilisent beaucoup leur contexte ?

**Réponse.** Non. Sur les trois trafics mesurés, le même volume de tokens coûte de 12 à 34 % de moins chez OVH. Scaleway est aussi 2 à 4 fois plus lent sur les tâches d'agents.

## Prix (€/M tokens, HT, relevés le 2026-12-02)

| Fournisseur | Modèle | Entrée | Entrée en cache | Sortie |
|---|---|---|---|---|
| Scaleway | `deepseek-v4.1-flash-1017` | 0,60 | 0,12 | 1,80 |
| OVH AI Endpoints | `DeepSeek-V4.1-Flash-1017` | 0,27 | — (pas de cache) | 1,08 |

Avec un taux de cache h, l'entrée chez Scaleway coûte 0,60 − 0,48·h €/M. Elle ne passe sous les 0,27 € d'OVH qu'au-delà de **h ≈ 69 %**.

Ce seuil monte à **environ 72 %** une fois la sortie comptée : la sortie représente environ 2 % des tokens d'entrée d'un agent, et elle est plus chère chez Scaleway.

## Protocole

- Tous les appels partent **directement chez les fournisseurs**, sans passer par la LLM Gateway.
- Scaleway passe par `SCALEWAY_API_BASE_URL`. OVH passe par `https://oai.endpoints.kepler.ai.cloud.ovh.net/v1`.
- Le coût est **recalculé à partir des tokens renvoyés** par chaque fournisseur (`prompt_tokens`, `cached_tokens`, `completion_tokens`), au prix public. Ce n'est pas un montant de facture.
- Plafond de dépense : 10 € par type de trafic.

| Trafic | Outil | Contenu |
|---|---|---|
| Conversation | `cache-cost/chat_probe.py` | 5 conversations scriptées de 10 à 11 tours (EN/FR). Prompt système commun d'environ 2,5k tokens, historique complet renvoyé à chaque tour. 51 appels par fournisseur. |
| Code | `cache-cost/run_tasks.py --kind code` | Escouade Coding d'omnis, 3 tâches sur une copie de robfig/cron v3.0.1 (`squad-bench/fixtures/cron`), 2 répétitions. `go test ./...` lancé après chaque tâche. |
| Recherche web | `cache-cost/run_tasks.py --kind web` | Escouade Knowledge d'omnis, 4 questions, 3 répétitions. |

- **Bras omnis.** Chaque fournisseur a son propre bras, créé avec `squad-bench/setup-ab.sh` et les variables `PROVIDER_URL`/`PROVIDER_KEY_ENV`. Toute la flotte d'agents y tourne sur le modèle du fournisseur, avec `prompt_cache` désactivé : DeepSeek ne lit pas les marqueurs `cache_control`, et le cache de Scaleway est automatique.
- **Ordre d'exécution.** L'ordre des deux fournisseurs alterne à chaque répétition.
- **Tâches** : `squad-bench/tasks-cachecost.json`.

## Résultats

| Trafic | Scaleway : coût | Scaleway : cache | Scaleway : €/M tokens | OVH : coût | OVH : €/M tokens | Tokens de Scaleway facturés chez OVH | Durée médiane Scaleway / OVH |
|---|---|---|---|---|---|---|---|
| Conversation | 0,125 € | 46 % | — | 0,082 € | — | 0,083 € (−34 %) | 11,5 s / 10,2 s par appel |
| Code | 0,762 € | 62 % | 0,339 | 0,712 € | 0,288 | 0,649 € (−15 %) | 321 s / 177 s par tâche |
| Recherche web | 3,751 € | 61 % | 0,330 | 3,783 € | 0,280 | 3,216 € (−14 %) | 387 s / 91 s par tâche |

- **Colonne « facturé chez OVH ».** C'est la comparaison à comportement égal : les tokens consommés chez Scaleway, au tarif d'OVH.
- **Comparaison inverse.** Les tokens consommés chez OVH auraient coûté 0,163 € chez Scaleway pour la conversation, 1,549 € pour le code et 8,302 € pour le web, car ils seraient facturés sans cache.

**Coût moyen par tâche :**

| Tâche | Scaleway | OVH |
|---|---|---|
| code-entrycount | 0,114 € | 0,089 € |
| code-specstring | 0,122 € | 0,138 € |
| code-weekdays | 0,145 € | 0,129 € |
| web-ct | 0,018 € | 0,036 € |
| web-kserve | 0,598 € | 0,636 € |
| web-lmcache | 0,372 € | 0,539 € |
| web-moe | 0,262 € | 0,050 € |

**Qualité.**

- **Code** : les tests passent sur les 12 tâches (6/6 de chaque côté).
- **Recherche web** : la qualité n'a pas été évaluée, ce banc n'avait pas de juge.

## Lecture

1. **Le cache de Scaleway plafonne autour de 60 % en accès direct.**
   - Agrégé, il va de 46 à 62 % selon le trafic. La meilleure session a atteint 77 %.
   - Une première sonde avec un préfixe identique de 8k tokens a donné 0 %, 0 %, puis 99 % de cache : des requêtes consécutives ne tombent pas toujours sur un réplica qui a ce préfixe en cache.
   - Le seuil de rentabilité (~72 %) n'est jamais atteint.
2. **Le taux de 88 % mesuré par les runs Harbor de novembre ne se reproduit pas.** Ces runs passaient par la Gateway. Deux explications possibles :
   - la Gateway compte comme lus en cache des tokens qui ne sont pas facturés comme tels ;
   - ce taux n'existe que sur des sessions très longues.

   Pour trancher, il faut comparer avec la facture Scaleway.
3. **Les totaux par fournisseur sont dominés par le comportement des agents.**
   - Le même agent consomme des volumes très différents d'un essai à l'autre : un essai OVH de `web-lmcache` a consommé 2,5 M tokens, un essai Scaleway de `web-kserve` 3,15 M en atteignant la limite de 900 s.
   - Ces écarts masquent la différence de prix. Seule la comparaison à tokens égaux isole l'effet du tarif.
4. **Latence.** Chez Scaleway, les tâches d'agents prennent 1,8 à 4 fois plus longtemps. Les appels de conversation simples durent à peu près autant chez les deux fournisseurs.

## Limites

- **Échantillon réduit** : 6 tâches de code et 12 recherches par fournisseur. Les coûts par tâche varient d'un facteur 2 à 10 entre répétitions.
- **Coût non vérifié sur les factures.** Il est calculé à partir de l'usage renvoyé par les fournisseurs. À vérifier dans les consoles Scaleway et OVH : environ 4,6 € de chaque côté pour la journée, sondes et smoke test compris.
- **Réponses web non notées.** Les réponses de recherche n'ont pas été évaluées.
- **API Batches non testée.** L'API Batches de Scaleway (−50 %) ne convient pas à un usage interactif.

## Données

Fichiers dans `cache-cost/` :

| Fichier | Contenu |
|---|---|
| `chat-2026-12-02.jsonl` | Usage de chaque appel de conversation |
| `tasks-code-2026-12-02.jsonl` | Un enregistrement squad-bench par tâche de code, avec `eur`, `tests_pass` et `diff_lines` |
| `tasks-2026-12-02.jsonl` | Un enregistrement squad-bench par recherche web |
| `smoke.jsonl` | Essai à blanc (`web-ct`), exclu des totaux |
| `*-run.log` | Journaux d'exécution |
