# Guide d'entretien — phase 0

**But** : savoir si le problème est réel avant de construire le produit. Critère de décision du plan :
**au moins 1 voyageur sur 3** a perdu de l'argent ou du temps à cause d'une correspondance ratée au
cours des 12 derniers mois. En dessous, on revoit le produit avant d'aller plus loin.

**Objectif** : 15 voyageurs et 5 professionnels. 20 à 30 minutes chacun, en visio ou de vive voix.

## La règle d'or

Ne parlez **pas** du projet avant la fin. Posez des questions sur ce qui **s'est passé**, jamais sur
ce que la personne **ferait** : « paieriez-vous pour… ? » donne des réponses polies et fausses.
Quand une réponse est vague (« ça arrive souvent »), demandez : « La dernière fois, c'était quand ?
Racontez-moi. »

## Qui recruter

- **Voyageurs (15)** : personnes qui prennent le train **avec correspondance** au moins quelques fois
  par an. En priorité : billets séparés ou plusieurs opérateurs (OUIGO + TER, TER d'une autre région,
  trajets transfrontaliers), étudiants qui rentrent le week-end, personnes en déplacement pro.
  Évitez de n'interroger que des proches : visez au moins la moitié de personnes que vous connaissez peu.
- **Professionnels (5)** : responsables voyages ou assistants qui réservent pour d'autres, organisateurs
  d'événements ou de séminaires, petites agences, courtiers ou assureurs voyage.

Où les trouver : groupes Facebook / Discord d'étudiants et d'usagers TER, forums de navetteurs,
associations d'usagers, LinkedIn (« travel manager », « office manager »), votre entourage pour des
recommandations.

### Message de contact (voyageur)

> Bonjour, je fais une petite étude (non commerciale, 20 min) sur les correspondances en train. Je
> cherche des personnes qui prennent le train avec un changement. Seriez-vous d'accord pour me raconter
> votre dernier trajet de ce type, au téléphone ou en visio ? Merci !

### Message de contact (professionnel)

> Bonjour, j'étudie comment les entreprises gèrent les déplacements en train avec correspondance (retards,
> correspondances ratées). Accepteriez-vous un échange de 20 minutes sur votre façon de faire actuelle ?
> Je ne vends rien : je cherche à comprendre le terrain.

## Déroulé (voyageurs)

1. **Mise en route (1 min)** : « Merci. Il n'y a pas de bonne réponse, j'essaie de comprendre comment
   vous voyagez. Je peux prendre des notes ? »
2. **Racontez-moi votre dernier trajet en train avec une correspondance.**
   Relances : d'où à où ? quels trains ? combien de temps entre les deux ? un seul billet ou deux ?
3. **Avez-vous déjà raté une correspondance ? Que s'est-il passé ensuite ?**
   Relances : quand ? combien cela vous a coûté en argent (nouveau billet, taxi, hôtel) ? en temps ?
   un rendez-vous manqué ? avez-vous été remboursé ?
4. **Comment choisissez-vous aujourd'hui le temps entre deux trains ?**
   Relances : une règle ? déjà pris plus de marge « au cas où » ? combien de temps perdu à attendre ?
5. **Achetez-vous parfois des billets séparés ? Pourquoi ?** (prix, opérateurs différents…)
6. **Quels outils consultez-vous avant de réserver ? Et le jour du départ ?**
   (SNCF Connect, Trainline, Google Maps, applis régionales, rien…)
7. **La dernière fois que vous avez douté d'une correspondance, qu'avez-vous fait ?**
8. **Clôture** : « Si je construis quelque chose là-dessus, puis-je vous recontacter ? Connaissez-vous
   quelqu'un d'autre que je pourrais interroger ? » Puis seulement : présentez le projet en une phrase
   et proposez la liste d'attente.

## Questions en plus pour les professionnels

- **Qui organise les déplacements dans votre structure ? Combien par mois ?**
- **Que coûte un rendez-vous manqué** (client, réunion, prestataire) ? Un exemple récent ?
- **Avez-vous déjà payé un outil ou un service pour réduire ce risque ? Qui a signé, pour quel montant ?**
- Comment gérez-vous aujourd'hui un collaborateur bloqué après une correspondance ratée ?

## Prise de notes

Remplissez une ligne par entretien dans [grille.csv](grille.csv), le jour même (ouvrable dans Excel ou
LibreOffice). Notez les **chiffres et les citations** exactes, pas vos impressions. Colonnes clés :

- `perte_12_mois` : `oui` si la personne a perdu de l'argent **ou** du temps à cause d'une correspondance
  ratée dans les 12 derniers mois, sinon `non` ;
- `cout_euros`, `temps_perdu_h` : ce qui a été dit, vide si non mentionné ;
- `marge_habituelle_min` : la marge qu'elle prend d'habitude entre deux trains ;
- `outils` : ce qu'elle utilise aujourd'hui ;
- `a_paye_outil` (pros) et `montant` ;
- `citation` : la phrase la plus parlante.

Le critère : nombre de `oui` dans `perte_12_mois` / nombre de voyageurs >= 1/3.
