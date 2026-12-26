# Livrets

La section Livrets permet de composer des documents multi-sessions et de piloter des actions en lot.

## Liste des livrets

- Creer un livret (titre, sous-titre, description)
- Choisir les champs de template a inclure
- Suivre le statut du livret: Brouillon, Pret, Archive

## Detail d'un livret

- Ajouter des sessions via une modale
- Ajouter des chapitres (texte libre, nouvelle page optionnelle)
- Reordonner les elements (fleches ou glisser-deposer)
- Retirer des sessions ou chapitres
- Ouvrir une session directement depuis le livret

## Synthese multi-documents

Un livret de type **Synthese** a un onglet **Synthese**, qui construit un plan a partir des idees de ses sessions. Le type se choisit a la creation, ou plus tard avec **Modifier**.

1. **Idees**: l'onglet indique les sessions dont les idees manquent ou ne sont plus a jour, et permet de les extraire
2. **Regrouper les idees**: les idees proches de toutes les sessions sont reunies en groupes. L'angle et la longueur visee sont facultatifs
3. **Creer le plan**: les groupes deviennent les sections d'un plan en chapitres
4. **Modifier le plan**: renommer, reordonner, deplacer une section ou la sortir du plan

Relancer une etape cree une nouvelle version: les precedentes, avec leurs modifications, restent disponibles. Les idees que le modele n'a pas classees sont listees en bas de page.

Le regroupement et le plan sont lances par les publieurs et les administrateurs; les editeurs peuvent modifier le plan. Tout est verrouille quand le livret est **Pret** ou **Archive**.

## Exports et traitements

- Exporter en PDF, Markdown ou Word
- Exporter/importer la composition en CSV
- Lancer des etapes de pipeline en lot sur les sessions incluses

## Regle importante

Le passage au statut **Pret** requiert que toutes les sessions incluses soient au statut **Validee**.
