# Verda Inference contre la flotte omnis — 2026-12-05

**Question.** Que coûtent, et que valent, les trois modèles de Verda (DeepSeek 4.1 Flash, GLM 5.4, Kimi K3.1 Pro) face aux modèles qu'omnis utilise aujourd'hui ?

**Réponse.**

- **DeepSeek 4.1 Flash chez Verda** coûte de 25 à 30 fois moins que la flotte, et encore 7 à 8 fois moins au prix normal, hors promotion. Il est aussi bon en code (tests 6/6), mais moins bon en recherche web (6,2/10 contre 7,3).
- **Kimi K3.1 Pro** donne les meilleures réponses de recherche (7,9/10). Au token, son prix est proche de celui de Sonnet 5.5, mais il consomme plus de tokens : la recherche coûte 1,5 fois plus, le code 3 fois plus.
- **GLM 5.4 chez Verda n'est pas utilisable en l'état.** Ses sorties sont parfois corrompues (mots déformés, texte chinois parasite, réponses inachevées) : 5,4/10 en recherche, avec 9 notes sur 16 à 5 ou moins.

## Prix (par million de tokens, relevés le 2026-12-05)

Les prix Verda sont en dollars ([catalogue](https://api.verda.com/v1/inference/catalog)). La flotte omnis est facturée aux prix du catalogue `config/models.json` (passerelle ChapsVision), sans devise explicite.

| Modèle | Entrée | Entrée en cache | Sortie | Remarque |
|---|---|---|---|---|
| Verda `deepseek-4-1-flash-1017` | 0,075 | 0,003 | 0,30 | promo −75 %, sans date de fin ; prix normal 0,30 / 0,012 / 1,20 |
| Verda `glm-5-4` | 0,98 | 0,182 | 3,08 | promo −30 % jusqu'au 15/12 ; prix normal 1,40 / 0,26 / 4,40 |
| Verda `kimi-k3-1-pro` | 1,90 | 0,19 | 9,50 | promo −5 % jusqu'au 04/01 ; prix normal 2,00 / 0,20 / 10,00 |
| omnis `premium` (Sonnet 5.5) | 2,10 | 0,21 | 10,50 | leader de chaque escouade dans le bras « flotte » |

Les trois modèles passent `model-probe` sans échec critique (tool calls en streaming, y compris sans paramètre). GLM refuse `tool_choice=required`, ce qu'omnis n'utilise pas. GLM et Kimi sont des modèles à raisonnement (`reasoning_content`) ; Kimi raisonne par défaut au maximum.

## Protocole

- Quatre serveurs omnis construits depuis `develop@2df76d6` avec `squad-bench/setup-ab.sh` :
  - **flotte** : `MODEL=tiered`, les rangs livrés, via la passerelle. En pratique `coder` et `knowledge_leader` tournent sur `premium`, et ils ont fait tout le travail : aucun sous-agent n'a été appelé.
  - **ds**, **glm**, **kimi** : toute la flotte forcée sur un modèle Verda, appelé en direct (`PROVIDER_URL=https://inference.verda.com/v1`).
- **Tâches** : `squad-bench/tasks-cachecost.json`, avec 2 répétitions et un ordre des bras tourné à chaque répétition. Le lanceur est `provider-cost/run_arms.py`.
  - **Code** (escouade Coding) : 3 tâches sur `fixtures/cron`, avec `go test ./...` lancé après chaque tâche.
  - **Recherche web** (escouade Knowledge) : 4 questions.
- **Coût** : calculé à partir des tokens que renvoie chaque fournisseur, au prix public. Ce n'est pas un montant de facture.
- **Qualité web** : notation à l'aveugle de chaque réponse sur 10 par Claude Opus 5.5 et GPT-5.5 (`squad-bench/judge_modelcost.py`). Les 8 réponses d'une même question (4 bras × 2 répétitions) sont montrées ensemble au juge.

## Résultats

| Bras | Code : coût moyen | Code : tests | Code : durée médiane | Web : coût moyen | Web : note /10 | Web : notes ≤ 5 | Web : durée médiane |
|---|---|---|---|---|---|---|---|
| Flotte (Sonnet 5.5) | 0,077 | 6/6 | 83 s | 0,120 | 7,3 | 0/16 | 33 s |
| Verda DeepSeek 4.1 Flash | **0,003** | 6/6 | 88 s | **0,004** | 6,2 | 6/16 | 12 s |
| Verda GLM 5.4 | 0,150 | 6/6 | 169 s | 0,095 | 5,4 | 9/16 | 43 s |
| Verda Kimi K3.1 Pro | 0,229 | 6/6 | 141 s | 0,177 | **7,9** | 1/16 | 88 s |
| Verda mixte (Kimi leaders, DeepSeek sous-agents) | 0,209 | 6/6 | 144 s | 0,216 | 8,1 ¹ | 0/16 ¹ | 105 s |

¹ Note issue de la seconde notation, faite sur les 5 bras ensemble (voir « Bras mixte »). Les notes des autres bras viennent de la première notation, faite sur 4 bras.

Taux de cache : de 78 % (flotte, code) à 95 % (GLM et Kimi, code). Le cache Verda est automatique et efficace, nettement plus que les ~60 % de Scaleway en direct ([rapport du 2026-12-02](cache-cost-2026-12-02.md)).

**Prix ou comportement ?** Le tableau suivant facture les tokens consommés par chaque bras à différents tarifs, pour séparer l'effet du prix de celui du comportement de l'agent. Coût moyen par tâche :

| Tokens de… facturés au tarif → | Sonnet 5.5 | DS (promo) | DS (normal) | GLM (promo) | Kimi |
|---|---|---|---|---|---|
| Flotte, code | 0,077 | 0,002 | 0,009 | 0,037 | 0,069 |
| Kimi, code | 0,253 | 0,006 | 0,024 | 0,148 | 0,229 |
| Flotte, web | 0,120 | 0,004 | 0,014 | 0,058 | 0,108 |
| Kimi, web | 0,196 | 0,006 | 0,022 | 0,095 | 0,177 |

- **Kimi** : au token, il coûte à peu près le prix de Sonnet 5.5 (−10 %). Son surcoût vient de sa consommation : environ 3 fois plus de tokens en code, 1,6 fois plus en web.
- **GLM** : son tarif promotionnel est deux fois moins cher que Sonnet au token, mais il consomme plus que Kimi en code.
- **DeepSeek** : son tarif l'emporte quel que soit le comportement.

**Notes par question** (moyenne des deux juges et des deux répétitions) :

| Question | Flotte | DS | GLM | Kimi |
|---|---|---|---|---|
| web-ct (contrôle technique) | 7,5 | 7,8 | 8,5 | 8,4 |
| web-kserve | 7,5 | 5,5 | 6,0 | 7,0 |
| web-lmcache | 6,8 | 4,8 | 5,2 | 7,8 |
| web-moe | 7,5 | 6,8 | **1,8** | 8,5 |

## Lecture

1. **GLM 5.4 chez Verda produit des sorties corrompues.**
   - Les juges relèvent « vWILLM » au lieu de vLLM, « WALLET_SVC », des fragments de JSON, des consignes en chinois recopiées dans la réponse, des réponses inachevées qui recommencent, et des URL cassées.
   - Sur web-moe, les deux répétitions sont inutilisables.
   - Ce défaut ressemble à un problème de service (décodage, quantification) plutôt qu'au modèle lui-même : cela reste à vérifier, par exemple sur le même modèle chez un autre fournisseur. À ne pas utiliser en l'état.
2. **DeepSeek chez Verda est le candidat pour les tâches cheap.**
   - En code, il est aussi efficace que la flotte et donne le même résultat aux tests.
   - En recherche, les juges lui reprochent des affirmations fausses ou inventées : une formule de GPU multi-nœud erronée, des options KServe qui n'existent pas, des numéros d'issues douteux.
   - Il convient pour un rôle de collecte (sous-agent) plutôt que pour la synthèse finale.
3. **Kimi K3.1 Pro est la seule alternative de qualité à Sonnet 5.5.**
   - Il a la meilleure note en recherche, et Claude comme GPT le classent premier sur 2 questions sur 4.
   - Il coûte plus cher, à cause de sa consommation de tokens, et il est 2 à 3 fois plus lent : il raisonne par défaut au maximum. Un `reasoning_effort` plus bas réduirait peut-être l'écart ; cela n'a pas été testé.
4. **En code, ce banc ne départage pas la qualité.** Les 24 tâches passent toutes les tests, et elles sont trop simples pour séparer les modèles.

## Bras mixte : Kimi en leader, DeepSeek pour les sous-agents

**Configuration.** C'est la configuration livrée, avec une surcouche `provider-cost/overlay-mixed/models.json` dans la couche utilisateur :
- le rang `premium` (les leaders `coder` et `knowledge_leader`) passe sur Kimi K3.1 Pro ;
- les rangs `simple`, `balanced`, `high` et `hosted` (tous les sous-agents) passent sur DeepSeek 4.1 Flash.

Tous ces modèles sont appelés en direct chez Verda.

**Le mélange ne change presque rien, parce que les leaders ne délèguent pas.**
- **Recherche web.** `knowledge_leader` ne délègue jamais sur ces questions : il fait la recherche lui-même. Ce bras revient donc à Kimi seul, et ses écarts de coût avec le bras Kimi sont du bruit entre essais (0,216 contre 0,177).
- **Code.** `coder` a appelé `code_scout` (sur DeepSeek) dans 5 tâches sur 6. Chaque appel a coûté environ 0,0015, soit moins de 1 % du coût de la tâche : le coût reste celui de Kimi en leader (0,209 contre 0,229).

**Seconde notation, sur les 5 bras ensemble** (10 réponses par question, `web-scores-5arms-2026-12-05.jsonl`) :

| Bras | Note /10 | Notes ≤ 5 |
|---|---|---|
| Kimi K3.1 Pro | 8,1 | 0/16 |
| Mixte | 8,1 | 0/16 |
| Flotte (Sonnet 5.5) | 7,5 | 0/16 |
| DeepSeek 4.1 Flash | 6,4 | 4/16 |
| GLM 5.4 | 5,5 | 7/16 |

L'ordre est le même qu'à la première notation, sur 4 bras.

**Conclusion.** Faire tourner les sous-agents sur DeepSeek ne réduit le coût que si les leaders délèguent. Sur ce banc, ils ne le font quasiment pas : la facture dépend du modèle du leader. Pour mesurer le gain d'un tel mélange, il faut des tâches qui forcent la délégation (le banc à faux sous-agents de squad-bench, ou des tâches de code plus larges).

## Kimi en leader face à des sous-agents simulés

**Pourquoi ce banc.** Le bras mixte n'a presque pas délégué. Le banc à faux sous-agents (`squad-bench/README-leader-fake.md`) isole au contraire le comportement du leader : les sous-agents y sont remplacés par des réponses écrites d'avance, et l'information n'est accessible que par eux.

**Configuration.** Le bras mixte, avec en plus `fake_overlay.py` :
- les leaders `leader`, `k8s_leader` et `coder` sont sur `premium`, donc sur Kimi K3.1 Pro ;
- tous les membres des trois escouades sont simulés.

DeepSeek n'est donc pas exercé ici. Chaque jeu de scénarios a été lancé 3 fois (`--nonce`).

**Références.** Les résultats déjà enregistrés pour Sonnet 5.5 (`premium`) et Balanced, avec la configuration actuelle (rappel de délégation `turn_reminder` en place) :
- System et direct : `leader-fake-2026-11-v6-*reminder2-*` ;
- Kubernetes : `leader-fake-2026-11-k8s-*` ;
- Coding : `leader-fake-2026-11-coding-docs-*`, et `cd-review` tiré de `leader-fake-2026-11-coding-*`.

Un essai réussit quand la réponse contient les faits attendus (`quality_gate`) et que le leader a appelé les sous-agents comme le scénario le demande (`fake_gate`).

| Escouade | Balanced | Sonnet 5.5 | Kimi K3.1 Pro | Coût moyen par essai (B / S / K) | Durée médiane (B / S / K) |
|---|---|---|---|---|---|
| System (5 scénarios) | 23/25 | 15/15 | **15/15** | 0,011 / 0,023 / 0,027 | 11 / 11 / 16 s |
| Direct, sans délégation attendue (5) | 25/25 | 15/15 | **15/15** | 0,004 / 0,011 / 0,010 | 3 / 3 / 5 s |
| Kubernetes (5) | 14/15 | 13/15 | 11/15 | 0,012 / 0,036 / 0,040 | 9 / 14 / 31 s |
| Coding (5) | 13/15 | 15/15 | 10/15 | 0,030 / 0,035 / 0,075 | — / — / 51 s |

**Lecture.**

1. **Kimi délègue bien.**
   - Il délègue sans qu'on le lui demande : 3/3 sur System, 3/3 sur Kubernetes, alors que Sonnet ne l'a fait qu'une fois sur 3 sur Kubernetes.
   - Il lance en parallèle les questions indépendantes, il s'arrête après deux réponses vides, et il ne délègue pas quand ce n'est pas nécessaire (scénarios « direct » : 0 appel).
2. **En Coding, ses échecs viennent surtout du banc.**
   - Les bibliothèques des scénarios (`github.com/kestrelworks/…`) sont fictives. Kimi vérifie lui-même ce que rapporte `code_docs` : GitHub, pkg.go.dev et le proxy Go répondent 404.
   - Il refuse alors de donner la signature ou la valeur par défaut que le sous-agent a fournies : `cd-reword` 0/3, `cd-docs` et `cd-fanout` 2/3 chacun.
   - C'est un comportement défendable sur de vraies bibliothèques : il ne croit pas un sous-agent qui cite une page inexistante. Mais il double le coût (0,075 contre 0,035) et la durée.
   - Sur la boucle de relecture (`cd-review`), il réussit 3/3.
3. **Kubernetes : deux essais sur 15 n'ont pas fini dans les 420 s.**
   - Le premier (`k8-fanout`) avait déjà écrit sa réponse mais continuait à mettre à jour sa liste de tâches.
   - Le second (`k8-empty`) n'a produit aucun token ni aucun appel. Était-ce un blocage côté Verda ou côté modèle ? Ce n'est pas établi.
   - S'y ajoutent deux échecs de contenu : une réponse incomplète (`k8-unprompted`) et quatre appels au lieu de 3 au plus sur `k8-empty`.
4. **Coût.** Au token, Kimi coûte à peu près le prix de Sonnet, et il produit davantage de tokens. Il revient au même prix sur System et direct, 10 % plus cher sur Kubernetes, et 2 fois plus cher en Coding, à cause de ses vérifications.

Données : `provider-cost/fake/tasks-leader-fake*-kimi.jsonl`.

## Bras mixte avec de vrais sous-agents (System)

`tasks-leader-real.json` : l'escouade System réelle (leader Kimi, `investigator` DeepSeek) sur quatre questions dont la réponse est connue, sur une copie isolée du dépôt. 3 répétitions, omnis `develop` 2df76d6, comparées aux enregistrements de novembre (même rappel de délégation, flotte habituelle).

| | Balanced (9 rép.) | Sonnet 5.5 + flotte (3 rép.) | Mixte Kimi + DeepSeek (3 rép.) |
|---|---|---|---|
| Réponses correctes | 35/36 | 12/12 | **12/12** |
| Réponses vides | 0 | 0 | 0 |
| Délégation sur `lr-two` (deux questions indépendantes) | 2 appels, 7/9 | 2 appels, 3/3 | 2 appels en parallèle, 3/3 |
| Délégation sur les recherches en une étape | 0 | 0 | 0 |
| Durée de `lr-two` | 6–49 s | 29–45 s | 15–29 s |
| Coût moyen par essai | 0,011 | 0,020 | 0,013 |
| Coût de l'`investigator` sur `lr-two` | — | 0,023–0,040 | **0,001** |

1. **DeepSeek tient le rôle d'`investigator`.** Ses rapports suffisent au leader dans les 3 essais de `lr-two` : Kimi ne refait aucune recherche lui-même. Le 3ᵉ essai coûte deux fois plus, car Kimi y tient une liste de tâches (4 appels `todo_*`).
2. **Le sous-agent devient presque gratuit** : 0,001 par appel contre 0,02 à 0,04 pour le rang `high` de la flotte. Le coût restant est celui du leader Kimi.
3. **Kimi ne délègue pas les recherches en une étape**, comme Sonnet avec le rappel : il les fait lui-même en 3 à 8 s.

Limites : 12 essais, une seule escouade, des questions simples. Les coûts de novembre ont été calculés aux prix du catalogue de la passerelle, ceux du bras mixte aux prix Verda (dollar).

Données : `provider-cost/fake/tasks-leader-real-mixed.jsonl`.

## Limites

- Échantillon réduit : 6 tâches de code et 8 recherches par bras. Le coût d'une même tâche varie d'un facteur 2 entre répétitions.
- Coûts calculés à partir de l'usage renvoyé, non vérifiés sur la facture Verda. Devises différentes (dollar chez Verda).
- Le bras flotte ne fait travailler que les leaders sur Sonnet 5.5 : les rangs `balanced`, `hosted`, etc. n'ont pas été exercés par ces tâches.
- Ce banc ne mesure ni la stabilité ni les quotas de Verda (offre en preview) ; aucune erreur n'est survenue sur 56 essais.

## Données

Fichiers dans `provider-cost/` :

| Fichier | Contenu |
|---|---|
| `run_arms.py` | Lanceur multi-bras |
| `code-2026-12-05.jsonl` | Un enregistrement squad-bench par tâche de code, avec `cost`, `tests_pass` et `diff_lines` |
| `web-2026-12-05.jsonl` | Un enregistrement squad-bench par recherche web, avec la réponse |
| `web-scores-2026-12-05.jsonl` | Notes des juges, première notation (4 bras) |
| `web-scores-5arms-2026-12-05.jsonl` | Notes des juges, seconde notation (5 bras, bras mixte compris) |
| `overlay-mixed/models.json` | Surcouche du bras mixte |
| `*-run.log` | Journaux d'exécution |
