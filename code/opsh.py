#!/usr/bin/env python3
# opsh - mini-shell en Python (Projet 2, Systèmes d'Exploitation)
#
# Usage : python3 opsh.py                 -> mode interactif (prompt opsh>)
#         python3 opsh.py script.opsh     -> mode script (if / for / while)
#
# Idée générale : un shell est une boucle qui
#   1) lit une ligne  2) la découpe  3) crée un processus enfant (fork)
#   4) lance le programme dedans (exec)  5) attend qu'il finisse (wait)

import os        # appels système : fork, exec, pipe, dup2, waitpid...
import sys       # sys.exit, sys.argv, sys.stdout
import re        # expressions régulières (pour trouver $VAR et $(...))
import glob      # liste de fichiers (pour la complétion avec Tab)
import shlex     # découpe une ligne en mots en gérant les guillemets
import signal    # gestion des signaux (SIGINT, SIGCHLD)

try:
    import readline    # donne l'historique avec les flèches et la touche Tab
except ImportError:
    readline = None    # si le module n'existe pas, le shell marche quand même


# ------------------------------------------------------------
# Données globales du shell
# ------------------------------------------------------------

# variables du shell. Deux variables spéciales :
#   "?" = code de retour de la dernière commande ($?)
#   "!" = PID du dernier processus lancé en arrière-plan ($!)
variables = {"?": "0", "!": ""}

# liste de toutes les lignes tapées (pour la commande past)
historique = []

# ensemble des PID des processus en arrière-plan (pour les récupérer à leur fin)
fond = set()

# table des alias : nom opsh -> vraie commande Linux
ALIAS = {
    "list": "ls",
    "show": "cat",
    "copy": "cp",
    "move": "mv",
    "del": "rm",
    "newdir": "mkdir",
    "newfile": "touch",
}


# ------------------------------------------------------------
# Les builtins (commandes codées dans le shell lui-même)
# Chaque builtin reçoit la liste de ses arguments et renvoie un code de retour
# (0 = ok, autre chose = erreur)
# ------------------------------------------------------------

def b_go(args):
    # go = cd. Sans argument on va dans le dossier personnel (HOME)
    if args:
        dossier = args[0]
    else:
        dossier = os.path.expanduser("~")
    try:
        os.chdir(dossier)        # change le dossier courant DU PROCESSUS shell
    except OSError as e:
        print(f"go: {dossier}: {e.strerror}", file=sys.stderr)
        return 1
    return 0


def b_quit(args):
    # quit = exit : on arrête le shell
    sys.exit(0)


def b_path(args):
    # path = pwd : affiche le dossier courant
    print(os.getcwd())
    return 0


def b_say(args):
    # say = echo : affiche ses arguments séparés par des espaces
    print(" ".join(args))
    return 0


def b_info(args):
    # info = help : affiche la liste des commandes
    print("Builtins : go, quit, path, say, info, past, osinfo, export")
    print("Alias    : list, show, copy, move, del, newdir, newfile")
    print("Pipe     : cmd1 -> cmd2   (au lieu de |)")
    print("Autres   : > >> <   &   $VAR ${VAR} $? $!   $(cmd) `cmd`")
    return 0


def b_past(args):
    # past = history : affiche les commandes déjà tapées, numérotées
    for numero, ligne in enumerate(historique, 1):
        print(f"{numero}  {ligne}")
    return 0


def b_osinfo(args):
    print("Systèmes d'Exploitation -- UIR/ESIN")
    return 0


def b_export(args):
    # export VAR=valeur : crée la variable ET la met dans l'environnement
    # (l'environnement est copié dans les processus enfants, pas les variables simples)
    for arg in args:
        if "=" in arg:
            nom, valeur = arg.split("=", 1)    # coupe seulement au 1er "="
            variables[nom] = valeur
            os.environ[nom] = valeur
        elif arg in variables:
            os.environ[arg] = variables[arg]   # export d'une variable qui existe déjà
    return 0


# nom de la commande -> fonction qui l'exécute
BUILTINS = {
    "go": b_go, "quit": b_quit, "path": b_path, "say": b_say,
    "info": b_info, "past": b_past, "osinfo": b_osinfo, "export": b_export,
}

# Ces builtins doivent tourner dans le processus du shell lui-même.
# Si go tournait dans un enfant (fork), le chdir ne changerait que le dossier de
# l'enfant, qui meurt juste après : le shell, lui, resterait au même endroit.
# C'est pour ça que cd doit être un builtin. Pareil pour export (variables
# d'environnement) et quit (il faut arrêter le shell, pas un enfant).
EN_PARENT = ("go", "quit", "export")


# ------------------------------------------------------------
# Signaux
# ------------------------------------------------------------

def sigchld(signum=None, frame=None):
    # appelée quand un processus enfant se termine (signal SIGCHLD)
    # On fait waitpid sur les jobs en arrière-plan pour les "récolter".
    # Sans ça ils restent à l'état zombie : terminés mais toujours dans la
    # table des processus, car le parent n'a pas lu leur code de retour.
    for pid in list(fond):                     # list() = copie, car on modifie fond
        try:
            fini, _ = os.waitpid(pid, os.WNOHANG)   # WNOHANG = ne bloque pas
            if fini != 0:                      # 0 voudrait dire "pas encore fini"
                fond.discard(pid)
                print(f"\n[fin] processus {pid} terminé")
        except ChildProcessError:
            fond.discard(pid)                  # plus un enfant à nous, on l'oublie


# ------------------------------------------------------------
# Expansion : variables et substitution de commandes
# ------------------------------------------------------------

def valeur_variable(nom):
    # cherche d'abord dans les variables du shell, puis dans l'environnement
    return variables.get(nom, os.environ.get(nom, ""))


def capturer(commande):
    # exécute une commande et renvoie ce qu'elle a affiché (pour $(...))
    lecture, ecriture = os.pipe()          # un tube : ce qu'on écrit d'un côté sort de l'autre
    pid = forker()
    if pid == 0:
        # enfant : sa sortie standard (descripteur 1) est branchée sur le tube
        try:
            os.close(lecture)
            os.dup2(ecriture, 1)           # dup2(a, b) : le descripteur b devient une copie de a
            os.close(ecriture)
            executer_ligne(commande)
        finally:
            sys.stdout.flush()
            os._exit(0)                    # _exit : quitte tout de suite, sans repasser par le shell
    # parent
    os.close(ecriture)                     # sinon on ne verrait jamais la fin du tube
    with os.fdopen(lecture) as f:          # on lit le tube comme un fichier
        sortie = f.read()
    os.waitpid(pid, 0)                     # on attend l'enfant (évite le zombie)
    return sortie.rstrip("\n")             # on enlève les retours à la ligne de la fin


def expandre(ligne):
    # 1) $(commande) et `commande` -> remplacés par la sortie de la commande
    ligne = re.sub(r"\$\(([^()]*)\)", lambda m: capturer(m.group(1)), ligne)
    ligne = re.sub(r"`([^`]*)`", lambda m: capturer(m.group(1)), ligne)

    # 2) $VAR, ${VAR}, $?, $! -> remplacés par leur valeur
    def remplacer(m):
        nom = m.group(1) or m.group(2)     # groupe 1 = ${VAR}, groupe 2 = $VAR ou $? ou $!
        return valeur_variable(nom)
    return re.sub(r"\$\{(\w+)\}|\$(\w+|\?|!)", remplacer, ligne)
    # (limite : l'expansion se fait avant le découpage, donc les '...' ne protègent pas)


# ------------------------------------------------------------
# Redirections et lancement des commandes
# ------------------------------------------------------------

def extraire_redirections(tokens):
    # enlève ">", ">>", "<" et le fichier qui suit de la liste des mots
    # renvoie (mots restants, fichier d'entrée, fichier de sortie, ajout ?)
    mots = []
    entree = None
    sortie = None
    ajout = False
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in (">", ">>", "<"):
            if i + 1 >= len(tokens):
                raise ValueError(f"fichier manquant après {t}")
            if t == "<":
                entree = tokens[i + 1]
            else:
                sortie = tokens[i + 1]
                ajout = (t == ">>")
            i += 2                         # on saute le symbole ET le nom de fichier
        else:
            mots.append(t)
            i += 1
    return mots, entree, sortie, ajout


def forker():
    # fork() duplique le processus : renvoie 0 dans l'enfant, le PID de l'enfant dans le parent
    # on vide d'abord les buffers d'affichage, sinon l'enfant recopierait le texte en attente
    sys.stdout.flush()
    sys.stderr.flush()
    return os.fork()


def lancer_commande(segment):
    # tourne DANS l'enfant : applique les redirections puis lance la commande
    # Cette fonction ne revient jamais : elle finit par exec ou par os._exit.
    # (sinon l'enfant continuerait à faire tourner la boucle du shell !)
    try:
        tokens = shlex.split(segment)
        tokens, entree, sortie, ajout = extraire_redirections(tokens)
        if not tokens:
            raise ValueError("commande vide")

        # < fichier : on ouvre le fichier et il devient l'entrée standard (descripteur 0)
        if entree:
            fd = os.open(entree, os.O_RDONLY)
            os.dup2(fd, 0)
            os.close(fd)

        # > fichier ou >> fichier : le fichier devient la sortie standard (descripteur 1)
        if sortie:
            options = os.O_WRONLY | os.O_CREAT
            if ajout:
                options |= os.O_APPEND     # >> : on écrit à la fin
            else:
                options |= os.O_TRUNC      # >  : on vide le fichier d'abord
            fd = os.open(sortie, options, 0o644)
            os.dup2(fd, 1)
            os.close(fd)

        nom = tokens[0]

        # builtin : on exécute la fonction Python, puis l'enfant s'arrête
        if nom in BUILTINS:
            statut = BUILTINS[nom](tokens[1:])
            sys.stdout.flush()
            os._exit(statut)

        # commande externe : on traduit l'alias si besoin, puis exec
        commande = ALIAS.get(nom, nom)
        try:
            # exec REMPLACE le programme de l'enfant par la commande (même PID)
            # execvp cherche la commande dans les dossiers du PATH
            os.execvp(commande, [commande] + tokens[1:])
        except FileNotFoundError:
            print(f"opsh: commande introuvable : {nom}", file=sys.stderr)
            os._exit(127)                  # 127 = code habituel de "commande introuvable"
    except BaseException as e:
        print(f"opsh: {e}", file=sys.stderr)
        os._exit(1)


def executer_pipeline(segments, arriere_plan):
    # lance une ou plusieurs commandes reliées par des tubes (pipes)
    # ex : show f.txt -> wc -l  =  2 segments, la sortie du 1er alimente le 2e
    n = len(segments)
    tubes = [os.pipe() for _ in range(n - 1)]    # n commandes -> n-1 tubes
    pids = []

    # pendant l'exécution, le shell ignore Ctrl+C : seul l'enfant doit le recevoir
    ancien = signal.signal(signal.SIGINT, signal.SIG_IGN)

    for i, segment in enumerate(segments):
        pid = forker()
        if pid == 0:
            # ---- code de l'enfant ----
            if not arriere_plan:
                signal.signal(signal.SIGINT, signal.SIG_DFL)   # Ctrl+C tue normalement l'enfant
            if i > 0:
                os.dup2(tubes[i - 1][0], 0)    # entrée = sortie du tube précédent
            if i < n - 1:
                os.dup2(tubes[i][1], 1)        # sortie = entrée du tube suivant
            for lecture, ecriture in tubes:    # l'enfant ferme tous les tubes d'origine
                os.close(lecture)              # (sinon wc -l n'aurait jamais de "fin de fichier")
                os.close(ecriture)
            lancer_commande(segment)
        # ---- code du parent ----
        pids.append(pid)
        if arriere_plan:
            fond.add(pid)

    for lecture, ecriture in tubes:            # le parent n'utilise pas les tubes : il les ferme
        os.close(lecture)
        os.close(ecriture)

    # commande en arrière-plan (&) : on n'attend pas, on rend le prompt tout de suite
    if arriere_plan:
        signal.signal(signal.SIGINT, ancien)
        variables["!"] = str(pids[-1])
        print(f"[bg] {pids[-1]}")
        sigchld()                              # au cas où le job serait déjà fini
        return 0

    # premier plan : on attend chaque enfant avec waitpid
    statut = 0
    for pid in pids:
        _, etat = os.waitpid(pid, 0)
        code = os.waitstatus_to_exitcode(etat)     # code de sortie (négatif si tué par un signal)
        if code < 0:
            statut = 128 - code                    # convention : 128 + numéro du signal
        else:
            statut = code                          # on garde celui de la dernière commande
    signal.signal(signal.SIGINT, ancien)
    return statut


def executer_ligne(ligne):
    # traite une ligne complète et renvoie son code de retour
    ligne = ligne.strip()
    if not ligne or ligne.startswith("#"):        # ligne vide ou commentaire
        return 0

    try:
        # & à la fin = lancer en arrière-plan
        arriere_plan = ligne.endswith("&")
        if arriere_plan:
            ligne = ligne[:-1].strip()

        ligne = expandre(ligne)                   # $VAR, $(...), etc.
        if not ligne.strip():
            return 0

        # on coupe sur "->" : chaque morceau est une commande du pipeline
        segments = [s.strip() for s in ligne.split("->")]

        statut = None
        # cas particulier : une seule commande, au premier plan
        if len(segments) == 1 and not arriere_plan:
            tokens = shlex.split(segments[0])
            if tokens and tokens[0] in EN_PARENT:
                # go / quit / export : exécutés directement dans le shell
                statut = BUILTINS[tokens[0]](tokens[1:])
            elif len(tokens) == 1 and re.match(r"^\w+=", tokens[0]):
                # affectation de variable : nom=valeur
                nom, valeur = tokens[0].split("=", 1)
                variables[nom] = valeur
                statut = 0

        # tout le reste passe par fork + exec
        if statut is None:
            statut = executer_pipeline(segments, arriere_plan)

    except ValueError as e:                       # erreur de guillemets, redirection incomplète...
        print(f"opsh: {e}", file=sys.stderr)
        statut = 1
    except OSError as e:                          # par ex. fork impossible
        print(f"opsh: {e}", file=sys.stderr)
        statut = 1

    variables["?"] = str(statut)                  # mémorise le code pour $?
    return statut


# ------------------------------------------------------------
# Mode script : if / for / while
# Syntaxe :
#   for x in a b c        while commande        if commande
#       ...                   ...                   ...
#   done                  done                  else
#                                               ...
#                                               fi
# Une condition est une commande : vraie si son code de retour est 0
# ------------------------------------------------------------

OUVRANTS = ("for", "while", "if")
FERMANTS = ("done", "fi")


def premier_mot(ligne):
    mots = ligne.split()
    if mots:
        return mots[0]
    return ""


def trouver_fin(lignes, debut):
    # cherche le done/fi qui ferme le bloc ouvert à la ligne "debut"
    # "profondeur" permet de gérer les blocs imbriqués
    profondeur = 0
    for i in range(debut, len(lignes)):
        mot = premier_mot(lignes[i])
        if mot in OUVRANTS:
            profondeur += 1
        elif mot in FERMANTS:
            profondeur -= 1
            if profondeur == 0:
                return i
    raise ValueError("bloc non fermé (done ou fi manquant)")


def trouver_else(lignes, debut, fin):
    # cherche le "else" qui appartient au if de la ligne "debut" (pas ceux des if imbriqués)
    profondeur = 0
    for i in range(debut, fin + 1):
        mot = premier_mot(lignes[i])
        if mot in OUVRANTS:
            profondeur += 1
        elif mot in FERMANTS:
            profondeur -= 1
        elif mot == "else" and profondeur == 1:
            return i
    return None


def executer_bloc(lignes):
    i = 0
    while i < len(lignes):
        ligne = lignes[i].strip()
        mot = premier_mot(ligne)

        if mot == "for":
            fin = trouver_fin(lignes, i)
            corps = lignes[i + 1:fin]                  # les lignes entre for et done
            mots = expandre(ligne).split()             # for x in a b c -> [for, x, in, a, b, c]
            if len(mots) < 3 or mots[2] != "in":
                raise ValueError("syntaxe : for VAR in valeurs...")
            for valeur in mots[3:]:
                variables[mots[1]] = valeur            # x prend chaque valeur à son tour
                executer_bloc(corps)
            i = fin + 1

        elif mot == "while":
            fin = trouver_fin(lignes, i)
            corps = lignes[i + 1:fin]
            condition = ligne.split(None, 1)[1]        # tout ce qui suit le mot "while"
            while executer_ligne(condition) == 0:      # tant que la commande réussit
                executer_bloc(corps)
            i = fin + 1

        elif mot == "if":
            fin = trouver_fin(lignes, i)
            sinon = trouver_else(lignes, i, fin)
            condition = ligne.split(None, 1)[1]
            if sinon is None:
                alors = lignes[i + 1:fin]
                autre = []
            else:
                alors = lignes[i + 1:sinon]
                autre = lignes[sinon + 1:fin]
            if executer_ligne(condition) == 0:
                executer_bloc(alors)
            else:
                executer_bloc(autre)
            i = fin + 1

        else:
            executer_ligne(ligne)                      # ligne normale
            i += 1


# ------------------------------------------------------------
# Complétion avec Tab
# ------------------------------------------------------------

COMMANDES = sorted(list(BUILTINS) + list(ALIAS))


def completer(texte, etat):
    # readline appelle cette fonction avec etat = 0, 1, 2... jusqu'à ce qu'on renvoie None
    options = [c for c in COMMANDES if c.startswith(texte)]    # noms de commandes
    options += glob.glob(texte + "*")                          # noms de fichiers
    if etat < len(options):
        return options[etat]
    return None


# ------------------------------------------------------------
# Programme principal
# ------------------------------------------------------------

def main():
    # quand un enfant se termine, sigchld() est appelée automatiquement
    signal.signal(signal.SIGCHLD, sigchld)

    if readline:
        readline.set_completer(completer)
        readline.parse_and_bind("tab: complete")

    # fichier de config ~/.opshrc : exécuté au démarrage s'il existe
    rc = os.path.expanduser("~/.opshrc")
    if os.path.isfile(rc):
        try:
            with open(rc) as f:
                executer_bloc(f.read().splitlines())
        except ValueError as e:
            print(f"opsh: .opshrc : {e}", file=sys.stderr)

    # mode script : python3 opsh.py script.opsh
    if len(sys.argv) > 1:
        try:
            with open(sys.argv[1]) as f:
                lignes = f.read().splitlines()
            executer_bloc(lignes)
        except (OSError, ValueError) as e:
            print(f"opsh: {e}", file=sys.stderr)
            sys.exit(1)
        sys.exit(int(variables["?"]))                  # code de retour = celui de la dernière commande

    # mode interactif : la boucle REPL (Read - Eval - Print - Loop)
    while True:
        try:
            ligne = input("opsh> ")
        except EOFError:                               # Ctrl+D = fin de saisie
            print()
            break
        except KeyboardInterrupt:                      # Ctrl+C au prompt : on ne quitte pas
            print()
            continue
        if ligne.strip():
            historique.append(ligne)
        executer_ligne(ligne)


main()