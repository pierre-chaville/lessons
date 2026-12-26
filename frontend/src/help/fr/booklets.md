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

Un livret de type **Synthese** a un onglet **Synthese**, qui construit un plan puis un texte a partir des idees de ses sessions. Le type se choisit a la creation, ou plus tard avec **Modifier**.

1. **Idees**: l'onglet indique les sessions dont les idees manquent ou ne sont plus a jour, et permet de les extraire
2. **Regrouper les idees**: les idees proches de toutes les sessions sont reunies en groupes. L'angle et la longueur visee sont facultatifs
3. **Creer le plan**: les groupes deviennent les sections d'un plan en chapitres
4. **Modifier le plan**: renommer, reordonner, deplacer une section ou la sortir du plan
5. **Rediger**: chaque section est redigee a partir des paragraphes des sessions et enregistree des qu'elle est prete. En cas d'echec, relancer ne redige que les sections manquantes

Dans la vue **Texte**, cliquer sur un numero de citation affiche le paragraphe cite et un lien vers la session. Chaque section peut etre modifiee ou redigee a nouveau; les paragraphes sans reference et les references invalides sont signales.

**Exporter la synthese** produit un document Word, PDF ou Markdown avec les citations numerotees et la liste des sources a la fin. Le bouton **Exporter** du livret exporte, lui, les sessions.

Relancer une etape cree une nouvelle version: les precedentes, avec leurs modifications, restent disponibles. Les idees que le modele n'a pas classees sont listees en bas de page.

Le regroupement, le plan et la redaction sont lances par les publieurs et les administrateurs; les editeurs peuvent modifier le plan et le texte. Tout est verrouille quand le livret est **Pret** ou **Archive**. Quand il est **Pret**, tous les utilisateurs peuvent lire la version actuelle dans la page **Syntheses**.

## Exports et traitements

- Exporter en PDF, Markdown ou Word
- Exporter/importer la composition en CSV
- Lancer des etapes de pipeline en lot sur les sessions incluses

## Regle importante

Le passage au statut **Pret** requiert que toutes les sessions incluses soient au statut **Validee**.
