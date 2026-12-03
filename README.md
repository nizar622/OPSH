# opsh — Mini-shell en Python
 
Projet semestriel de **Systèmes d'Exploitation** (UIR / ESIN) — Projet 2.
 
`opsh` est un interpréteur de commandes écrit en Python. Il lit une commande, crée un processus enfant avec `fork`, lance le programme avec `exec`, puis attend sa fin avec `wait`, comme le fait Bash. Il utilise directement les appels système du module `os` (`fork`, `execvp`, `pipe`, `dup2`, `waitpid`).
 
## Membres du groupe
 
- Nizar Eljirari
- Youssef Morjane
- Amine Elkharki
 
## Prérequis
 
- Linux (ou WSL sous Windows), car le projet utilise `fork`
- Python **3.9 ou plus**
 
Pour vérifier votre version :
 
```bash
python3 --version
```
 
## Installation et lancement
 
```bash
# 1. Cloner le dépôt
git clone <lien-du-depot>
cd <nom-du-depot>/code
 
# 2. Mode interactif
python3 opsh.py
 
# 3. Mode script
python3 opsh.py script.opsh
```
 
Pour quitter le shell : `quit` ou `Ctrl+D`.
 
## Commandes disponibles
 
### Builtins
 
| Bash | opsh | Description |
|------|------|-------------|
| `cd` | `go` | changer de dossier |
| `exit` | `quit` | quitter le shell |
| `pwd` | `path` | afficher le dossier courant |
| `echo` | `say` | afficher du texte |
| `help` | `info` | afficher l'aide |
| `history` | `past` | afficher l'historique |
| `\|` | `->` | pipe |
| | `osinfo` | affiche `Systèmes d'Exploitation -- UIR/ESIN` |
| `export` | `export` | exporter une variable vers l'environnement |
 
### Alias
 
| Bash | opsh |
|------|------|
| `ls` | `list` |
| `cat` | `show` |
| `cp` | `copy` |
| `mv` | `move` |
| `rm` | `del` |
| `mkdir` | `newdir` |
| `touch` | `newfile` |
 
Toutes les autres commandes (`wc`, `sleep`, `ps`, `grep`...) sont lancées directement avec `execvp`.
 
## Fonctionnalités
 
- **Redirections** : `>` (écrase), `>>` (ajoute), `<` (entrée)
- **Pipes** avec `->`, y compris plusieurs à la suite
- **Arrière-plan** avec `&` et récupération des processus terminés (`SIGCHLD`, pas de zombie)
- **Signaux** : `Ctrl+C` n'arrête pas le shell, seulement la commande en cours
- **Variables** : `$VAR`, `${VAR}`, `$?` (code de retour), `$!` (PID du dernier job en arrière-plan)
- **Substitution de commandes** : `$(...)` et les backticks
- **Fichier de config** `~/.opshrc` exécuté au démarrage
- **Historique** (flèches haut/bas) et **complétion** avec `Tab`
- **Mode script** avec `if` / `else` / `fi`, `for` / `done` et `while` / `done`
 
## Exemples
 
```text
opsh> list
opsh> go ..
opsh> path
opsh> say hello > f.txt
opsh> show f.txt
opsh> show f.txt -> wc -l
opsh> sleep 10 &
opsh> ps
opsh> osinfo
opsh> nom=Amine
opsh> say Bonjour $nom
opsh> say Dossier : $(path)
```
 
### Exemple de script (`script.opsh`)
 
```text
n=0
while test $n -lt 3
    say tour $n
    n=$(expr $n + 1)
done
 
for f in a b c
    say fichier $f
done
 
if test -f f.txt
    say f.txt existe
else
    say f.txt absent
fi
```
 
Dans un script, une condition est une commande : elle est vraie si son code de retour est `0`.
 
## Structure du dépôt
 
```text
.
├── code/
│   └── opsh.py        # code source commenté
├── report.pdf         # rapport (approche, difficultés, résultats)
├── demo.mp4           # vidéo de démonstration
└── README.md
```
 
## Limites connues
 
- Il faut mettre des espaces autour de `>`, `>>`, `<` et `->` (`say hi > f` fonctionne, `say hi>f` non).
- Les quotes simples `'...'` n'empêchent pas l'expansion de `$VAR`.
- Les `$(...)` imbriqués ne sont pas gérés.
- Le job control (`jobs`, `fg`, `bg`), optionnel dans le sujet, n'est pas implémenté.
 
## Concepts du cours utilisés
 
- Programme et processus, `fork` / `exec` / `wait`
- Pourquoi `go` (`cd`) doit être un builtin : un `chdir` dans un enfant ne change pas le dossier du shell
- Redirections et descripteurs de fichiers 0, 1 et 2 (`dup2`)
- Pipes comme communication entre processus (IPC)
- Signaux (`SIGINT`, `SIGCHLD`), processus zombies et orphelins
- Variables d'environnement
