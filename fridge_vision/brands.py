"""Clean brand names: "presdent" becomes "Président", on a cheese as on a butter.

A brand is looked up in what was corrected before, then in the list below, then, if a key is set, with a
decision model of OpenCode Go. That model picks an answer from the list: it cannot invent a brand.
It only receives the product name, the brand read and the group, never an image.
"""
import difflib
import functools
import logging
import os
import threading
import time
from pathlib import Path

import httpx

from .storage import norm, read_json, write_json

log = logging.getLogger("fridge_vision.brands")

# Decision models are the part of OpenCode Go open to any client; its chat models are for coding agents.
URL = "https://opencode.ai/inference/go/systemone/v1/systemone"
MODEL = "jev-1.16"
NONE = "aucune de ces marques"
MIN_READ = 0.7     # probability needed to correct a brand that was read
MIN_MISSING = 0.9  # and to complete a missing one, from the product name alone
TYPO = 0.85        # likeness of two spellings of the same brand
RETRY_SECONDS = 600
QUESTIONS_PER_ROUND = 20

CATALOGUE = {
    "fromages": "Président, Caprice des Dieux, Kiri, La Vache qui rit, Babybel, Boursin, Saint Môret, Philadelphia, "
                "Paysan Breton, Entremont, Leerdammer, Galbani, Islos, Salakis, Soignon, Chavroux, Saint Agur, "
                "Roquefort Société, Cœur de Lion, Lanquetot, Le Rustique, Chaussée aux Moines, Saint Albray, "
                "Etorki, P'tit Basque, Rouy, Tartare, Apérivrais, Ficello, Cantorel, Giovanni Ferrari, Zanetti, "
                "Parmareggio, Richesmonts, Juraflore, Pochat, Lou Pérac, Casa Azzurra, Croisés",
    "beurre et crème": "Président, Elle & Vire, Paysan Breton, Grand Fermage, Isigny Sainte-Mère, Échiré, Lescure, "
                       "Beurre Bordier, Bridelice, Bridélight, St Hubert, Fruit d'Or, Primevère, Planta Fin, Carlsbourg",
    "yaourts, skyr et desserts": "Danone, Activia, Danette, Actimel, Taillefine, Light & Free, HiPRO, Yoplait, "
                                 "Panier de Yoplait, Perle de Lait, Petits Filous, Yop, La Laitière, Nestlé, Siggi's, "
                                 "Délisse, Malo, Michel et Augustin, Mamie Nova, Bonne Maman, La Fermière, Rians, "
                                 "Les 2 Vaches, Vrai, Fage, Triballat Noyal, Sojasun, Alpro, Andros, Arla, Ehrmann, "
                                 "Isey Skyr, Marie Morin, Baïko, Kinder, Milka, Oreo, Gü",
    "laits et boissons végétales": "Lactel, Candia, Grandlait, Viva, Matin Léger, Oatly, Alpro, Bjorg, Sojade, "
                                   "Provamel, Innocent, C'est qui le Patron ?!, Eurial",
    "viandes et charcuterie": "Fleury Michon, Herta, Madrange, Justin Bridou, Cochonou, Aoste, Daniel Dessaint, "
                              "Brocéliande, Le Gaulois, Père Dodu, Loué, Maître CoQ, Charal, Bigard, Jean Caby, "
                              "Montorsi, Labeyrie, Delpeyrat, Bordeau Chesnel, Henaff, Petitgas, Socopa, Tendre & Plus, "
                              "Reghalal, Isla Délice, Jean Rozé, Monique Ranou",
    "poissons": "Labeyrie, Petit Navire, Saupiquet, Findus, Delpierre, Coraya, Fleury Michon, Connétable, "
                "Parmentier, Kritsen, Ocean's",
    "légumes, salades et herbes": "Bonduelle, Florette, Les Crudettes, Saint Eloi, D'aucy, Cassegrain, Savéol, "
                                  "Priméale, Darégal, Pom'Alliance, Lunor, Géant Vert, Créaline",
    "sauces et conserves": "Heinz, Amora, Maille, Bénédicta, Lesieur, Panzani, Barilla, Buitoni, Mutti, Sacla, "
                           "Tabasco, Kikkoman, Savora, Hellmann's, Puget, Tramier, Old El Paso, Suzi Wan, Tipiak, "
                           "Zapetti, Cirio, Knorr, Liebig, Nutella, St Dalfour, Materne, Pom'Potes, Vahiné",
    "plats préparés": "Marie, Sodebo, Fleury Michon, Weight Watchers, Picard, Garden Gourmet, HappyVore, La Vie, "
                      "Herta, L'Atelier Blini, Giovanni Rana, Lustucru, Saint Jean, Daunat, Bonduelle, "
                      "Pierre Martinet, Ker Cadélac, Croustipate, Tipiak",
    "boissons": "Coca-Cola, Pepsi, Orangina, Oasis, Schweppes, Fanta, Sprite, Lipton, Fuze Tea, Tropicana, Innocent, "
                "Joker, Andros, Pago, Minute Maid, Perrier, San Pellegrino, Evian, Volvic, Vittel, Contrex, Hépar, "
                "Cristaline, Badoit, Salvetat, Quézac, Teisseire, Red Bull, Monster, Heineken, Leffe, Kronenbourg, "
                "Desperados, 1664, Grimbergen, Affligem",
    "marques de magasin": "Carrefour, Carrefour Bio, Auchan, Leclerc, Marque Repère, Casino, Monoprix, Franprix, "
                          "U Bio, Intermarché, Pâturages, Chabrior, Milbona, Envia, Lidl, Aldi, Cora, "
                          "Picard, Biocoop, Grand Frais, Delhaize, Boni, Everyday",
}


def _options() -> dict[str, str]:
    options: dict[str, list[str]] = {}
    for category, names in CATALOGUE.items():
        for name in names.split(", "):
            options.setdefault(name, []).append(category)
    return {name: ", ".join(categories) for name, categories in options.items()}


OPTIONS = _options()  # the model takes 255 choices at most, NONE included
KNOWN = {norm(name): name for name in OPTIONS}


@functools.lru_cache(1000)
def misspelt(read: str) -> str | None:
    close = difflib.get_close_matches(read, KNOWN, 1, TYPO) if len(read) >= 5 else []
    return KNOWN[close[0]] if close else None


class Decider:
    """Multiple-choice questions to a decision model. Never logs the key."""

    def __init__(self, key: str, model: str = MODEL, transport: httpx.BaseTransport | None = None):
        self.model = model
        self.client = httpx.Client(timeout=20, transport=transport, headers={
            "Authorization": f"Bearer {key}", "User-Agent": "fridgeio/1.0"})

    def choose(self, state: dict, instructions: str, options: dict[str, str]) -> tuple[str, float]:
        """Return the option and its probability. Raise ValueError with a message fit for the page."""
        body = {"model": self.model, "state": state, "questions": {
            "answer": {"type": "choice", "instructions": instructions, "criteria": options}}}
        try:
            response = self.client.post(URL, json=body)
        except httpx.HTTPError:
            raise ValueError("OpenCode ne répond pas.") from None
        if response.status_code in (401, 403):
            raise ValueError("OpenCode refuse la clé, ou l’abonnement Go n’est pas actif.")
        if response.status_code == 429:
            raise ValueError("La limite d’usage d’OpenCode Go est atteinte.")
        if not response.is_success:
            raise ValueError(f"OpenCode a refusé la demande ({response.status_code}).")
        try:
            answer = response.json()["answers"]["answer"]
            choice, probability = answer["choice"], float(answer["probabilities"][answer["choice"]])
        except (ValueError, LookupError, TypeError):
            raise ValueError("Réponse d’OpenCode illisible.") from None
        if choice not in options or not 0 <= probability <= 1:
            raise ValueError("Réponse d’OpenCode inattendue.")
        return choice, probability


class Brands:
    """data/brands.json: {"learnt": {brand read: brand}, "answers": {question: brand, "" when unsure}}"""

    def __init__(self, data_dir: Path, decider: Decider | None = None, clock=time.time):
        self.path, self.decider, self.clock = data_dir / "brands.json", decider, clock
        self.lock = threading.Lock()
        self.error: str | None = None
        self.quiet_until = 0.0

    @classmethod
    def from_env(cls, data_dir: Path, env=os.environ) -> "Brands":
        key = env.get("OPENCODE_API_KEY", "").strip()
        return cls(data_dir, Decider(key, env.get("OPENCODE_DECISION_MODEL", "").strip() or MODEL) if key else None)

    def _read(self) -> dict:
        return {"learnt": {}, "answers": {}, **(read_json(self.path) or {})}

    @staticmethod
    def _question(name: str, brand: str) -> str:
        return f"{norm(name)}|{norm(brand)}"

    def clean(self, name: str, brand: str) -> str | None:
        """The right brand, "" when nothing better is known, None when the model was not asked yet."""
        book, read = self._read(), norm(brand)
        if read in KNOWN:
            return KNOWN[read]
        if read in book["learnt"]:
            return book["learnt"][read]
        if close := misspelt(read):
            return close
        return book["answers"].get(self._question(name, brand))

    def known(self, brand: str) -> bool:
        """A brand of the list, or one confirmed by hand."""
        return norm(brand) in KNOWN or norm(brand) in {norm(b) for b in self._read()["learnt"].values() if b}

    def learn(self, read: str, right: str) -> None:
        """Remember a correction made by hand. A real brand that was misread says nothing general."""
        if right and norm(read) not in KNOWN and norm(read) not in ("", norm(right)):
            with self.lock:
                book = self._read()
                book["learnt"][norm(read)] = right
                write_json(self.path, book)

    def keep(self, name: str, brand: str) -> None:
        """The brand is right as it is: stop suggesting another one."""
        with self.lock:
            book = self._read()
            if brand:
                book["learnt"][norm(brand)] = brand
            else:
                book["answers"][self._question(name, brand)] = ""
            write_json(self.path, book)

    def ask(self, products: list[tuple[str, str, str]]) -> None:
        """Ask the model about each (name, brand, group) still unknown. Each question is asked once."""
        if not self.decider or self.clock() < self.quiet_until:
            return
        asked = 0
        for name, brand, group in products:
            if asked >= QUESTIONS_PER_ROUND:
                return
            if self.clean(name, brand) is not None:
                continue
            asked += 1
            try:
                found = self._decide(name, brand, group)
            except ValueError as error:
                self.error, self.quiet_until = str(error), self.clock() + RETRY_SECONDS
                log.warning("brand model: %s", error)
                return
            self.error = None
            with self.lock:
                book = self._read()
                book["answers"].setdefault(self._question(name, brand), found)
                write_json(self.path, book)

    def _decide(self, name: str, brand: str, group: str) -> str:
        if brand:
            question = ("A camera read `brand_read` on this product sold in a French supermarket, perhaps with wrong "
                        "letters. Which brand is it? The spelling must be close and the brand must sell this kind of "
                        f"product. Otherwise answer '{NONE}'.")
        else:
            question = ("No brand was read on this product sold in a French supermarket. Does its name belong to one "
                        f"single brand? For a generic name such as butter or ham, answer '{NONE}'.")
        choice, probability = self.decider.choose(
            {"product": name, "brand_read": brand, "group": group}, question,
            {**OPTIONS, NONE: "generic product, or a brand missing from this list"})
        return choice if choice != NONE and probability >= (MIN_READ if brand else MIN_MISSING) else ""
