#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the app's string catalogs (Localizable.xcstrings, InfoPlist.xcstrings).

The original six languages use the tables below. Simplified Chinese and Russian
are kept in Tools/zh-Hans.json and Tools/ru.json, keyed by catalog and string ID.
Where the
web remote already says the same thing (sound settings, their notes, the slow
first listing…), the wording is taken from tools/locales so the two apps agree;
everything else is in OWN below.

    python3 apps/ios/Tools/make_strings.py
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
RES = HERE.parent / "HAPRevival" / "Resources"
LANGS = ["en", "fr", "de", "es", "it", "ja"]
# Languages kept in Tools/<language>.json, with the plural categories each needs.
PLURAL_CATEGORIES = {"zh-Hans": ("other",), "ru": ("one", "few", "many", "other")}

LOCALES = {l: json.loads((REPO / "tools" / "locales" / f"{l}.json").read_text(encoding="utf-8")) for l in LANGS}

# App key -> key in tools/locales (the web remote's catalogue).
BORROWED = {
    "playback.title": "web.playback.title",
    "sleep.title": "web.playback.sleep",
    "vol.fixed": "web.vol.no_amp",
    "vol.title": "web.playback.volume",
    "lib.artists": "web.lib.artists",
    "lib.albums": "web.lib.albums",
    "lib.playlists": "web.lib.playlists",
    "list.playAll": "web.lib.play_all",
    "lib.favorites": "web.lib.favorites",
    "catalog.slowNote": "web.lib.slow_note",
    "search.index.explain": "web.lib.no_index",
    "search.index.build": "web.lib.build_index",
    "search.index.building": "web.lib.indexing",
    "about.title": "web.about.title",
    "power.standby.confirm": "web.confirm_standby",
}

# key -> [en, fr, de, es, it, ja]
OWN = {
    # tabs
    "tab.home": ["Home", "Accueil", "Start", "Inicio", "Home", "ホーム"],
    "tab.search": ["Search", "Rechercher", "Suche", "Buscar", "Cerca", "検索"],
    "tab.library": ["Library", "Bibliothèque", "Mediathek", "Biblioteca", "Libreria", "ライブラリ"],
    "tab.player": ["Player", "Platine", "Player", "Reproductor", "Lettore", "プレーヤー"],
    # common
    "common.cancel": ["Cancel", "Annuler", "Abbrechen", "Cancelar", "Annulla", "キャンセル"],
    "common.close": ["Close", "Fermer", "Schließen", "Cerrar", "Chiudi", "閉じる"],
    "common.done": ["Done", "OK", "Fertig", "Listo", "Fine", "完了"],
    "common.more": ["More", "Plus", "Mehr", "Más", "Altro", "その他"],
    "common.play": ["Play", "Lire", "Abspielen", "Reproducir", "Riproduci", "再生"],
    "common.seeAll": ["See all", "Tout voir", "Alle", "Ver todo", "Vedi tutto", "すべて表示"],
    # home
    "home.greeting.morning": ["Good morning", "Bonjour", "Guten Morgen", "Buenos días", "Buongiorno", "おはようございます"],
    "home.greeting.afternoon": ["Good afternoon", "Bon après-midi", "Guten Tag", "Buenas tardes", "Buon pomeriggio", "こんにちは"],
    "home.greeting.evening": ["Good evening", "Bonsoir", "Guten Abend", "Buenas noches", "Buonasera", "こんばんは"],
    "home.recentlyAdded": ["Recently added", "Ajouts récents", "Neu hinzugefügt", "Añadido recientemente", "Aggiunti di recente", "最近追加した項目"],
    "home.favorites": ["Your favourites", "Vos favoris", "Deine Favoriten", "Tus favoritos", "I tuoi preferiti", "お気に入り"],
    "home.quick.favorites": ["Favourites", "Favoris", "Favoriten", "Favoritos", "Preferiti", "お気に入り"],
    "home.albums": ["Albums for today", "Albums du jour", "Alben für heute", "Álbumes para hoy", "Album di oggi", "今日のアルバム"],
    "home.artists": ["Artists", "Artistes", "Künstler", "Artistas", "Artisti", "アーティスト"],
    "home.playlists": ["Playlists", "Listes de lecture", "Playlists", "Listas", "Playlist", "プレイリスト"],
    "home.recentlyPlayed": ["Jump back in", "Réécouter", "Weiterhören", "Volver a escuchar", "Riascolta", "最近再生した項目"],
    # library
    "lib.title": ["Your Library", "Votre bibliothèque", "Deine Mediathek", "Tu biblioteca", "La tua libreria", "ライブラリ"],
    "lib.album": ["Album", "Album", "Album", "Álbum", "Album", "アルバム"],
    "lib.artist": ["Artist", "Artiste", "Künstler", "Artista", "Artista", "アーティスト"],
    "lib.playlist": ["Playlist", "Liste de lecture", "Playlist", "Lista", "Playlist", "プレイリスト"],
    "lib.sort": ["Sort", "Trier", "Sortieren", "Ordenar", "Ordina", "並べ替え"],
    "lib.sort.name": ["Title", "Titre", "Titel", "Título", "Titolo", "タイトル"],
    "lib.sort.artist": ["Artist", "Artiste", "Künstler", "Artista", "Artista", "アーティスト"],
    "lib.layout": ["Grid or list", "Grille ou liste", "Raster oder Liste", "Cuadrícula o lista", "Griglia o elenco", "グリッド／リスト"],
    "lib.clearFilter": ["Show everything", "Tout afficher", "Alles zeigen", "Mostrar todo", "Mostra tutto", "すべて表示"],
    "lib.addToPlaylist": ["Add to playlist", "Ajouter à une liste", "Zur Playlist hinzufügen", "Añadir a una lista", "Aggiungi a playlist", "プレイリストに追加"],
    "lib.addAlbumToPlaylist": ["Add album to a playlist", "Ajouter l'album à une liste", "Album zu einer Playlist hinzufügen", "Añadir el álbum a una lista", "Aggiungi l'album a una playlist", "アルバムをプレイリストに追加"],
    "artist.albums": ["Albums", "Albums", "Alben", "Álbumes", "Album", "アルバム"],
    # automatic playlists
    "auto.newlyAdded": ["Newly added", "Nouveautés", "Neu hinzugefügt", "Novedades", "Novità", "新規追加"],
    "auto.mostPlayed": ["Most played", "Les plus écoutés", "Meistgespielt", "Más escuchadas", "Più ascoltati", "よく再生"],
    "auto.leastPlayed": ["Least played", "Les moins écoutés", "Selten gespielt", "Menos escuchadas", "Meno ascoltati", "あまり再生していない"],
    "auto.recentlyPlayed": ["Recently played", "Écoutés récemment", "Zuletzt gespielt", "Escuchadas recientemente", "Ascoltati di recente", "最近再生"],
    # playlists
    "playlist.new": ["New playlist", "Nouvelle liste", "Neue Playlist", "Nueva lista", "Nuova playlist", "新規プレイリスト"],
    "playlist.new.hint": ["Made on the player, playable from its front panel", "Créée sur la platine, lisible depuis sa façade", "Auf dem Player angelegt, auch am Gerät abspielbar", "Se crea en el reproductor y se oye desde su panel", "Creata sul lettore, ascoltabile dal suo pannello", "プレーヤー本体に作成、本体からも再生できます"],
    "playlist.newName": ["Playlist name", "Nom de la liste", "Name der Playlist", "Nombre de la lista", "Nome della playlist", "プレイリスト名"],
    "playlist.create": ["Create", "Créer", "Anlegen", "Crear", "Crea", "作成"],
    "playlist.existing": ["Your playlists", "Vos listes", "Deine Playlists", "Tus listas", "Le tue playlist", "あなたのプレイリスト"],
    "playlist.automatic": ["Automatic", "Automatique", "Automatisch", "Automática", "Automatica", "自動"],
    "playlist.delete": ["Delete playlist", "Supprimer la liste", "Playlist löschen", "Eliminar lista", "Elimina playlist", "プレイリストを削除"],
    "playlist.deleted": ["Playlist deleted", "Liste supprimée", "Playlist gelöscht", "Lista eliminada", "Playlist eliminata", "プレイリストを削除しました"],
    "playlist.empty": ["No tracks yet. Add some from any album or list with a long press.", "Aucune piste pour l'instant. Ajoutez-en depuis un album ou une liste, par un appui long.", "Noch keine Titel. Füge welche aus einem Album oder einer Liste per langem Drücken hinzu.", "Aún no hay pistas. Añade desde cualquier álbum o lista con una pulsación larga.", "Ancora nessuna traccia. Aggiungine da un album o un elenco con una pressione prolungata.", "まだトラックがありません。アルバムやリストで長押しして追加できます。"],
    "playlist.pacingNote": ["One track at a time, with a pause between each: the player drops out if it is rushed.", "Une piste à la fois, avec une pause entre chaque : la platine décroche si on la presse.", "Ein Titel nach dem anderen, mit Pause dazwischen: Zu schnell, und der Player steigt aus.", "Una pista cada vez, con una pausa entre ellas: el reproductor se cae si se le apura.", "Una traccia alla volta, con una pausa tra l'una e l'altra: il lettore cade se lo si mette fretta.", "1曲ずつ間隔を空けて追加します。急ぐとプレーヤーが応答しなくなります。"],
    "playlist.saving": ["Saving on the player. This can take half a minute.", "Enregistrement sur la platine. Cela peut prendre une demi-minute.", "Wird auf dem Player gespeichert. Das kann eine halbe Minute dauern.", "Guardando en el reproductor. Puede tardar medio minuto.", "Salvataggio sul lettore. Può richiedere mezzo minuto.", "プレーヤーに保存しています。30秒ほどかかることがあります。"],
    "playlist.editFailed": ["The change did not go through. The list is back as it was.", "La modification n'est pas passée. La liste est revenue comme avant.", "Die Änderung hat nicht geklappt. Die Liste ist wieder wie vorher.", "El cambio no se hizo. La lista vuelve a estar como antes.", "La modifica non è riuscita. L'elenco è tornato com'era.", "変更できませんでした。リストは元に戻りました。"],
    "playlist.changed": ["The playlist changed on the player. Here it is again. Please try once more.", "La liste a changé sur la platine. La voici à jour. Réessayez.", "Die Playlist hat sich auf dem Player geändert. Hier ist sie neu. Bitte noch einmal versuchen.", "La lista cambió en el reproductor. Aquí está de nuevo. Inténtalo otra vez.", "La playlist è cambiata sul lettore. Eccola aggiornata. Riprova.", "プレーヤー側でプレイリストが変わりました。読み込み直しました。もう一度お試しください。"],
    "list.playFailed": ["The list did not start. Please try again.", "La liste n'a pas démarré. Réessayez.", "Die Liste ist nicht gestartet. Bitte noch einmal versuchen.", "La lista no empezó. Inténtalo otra vez.", "L'elenco non è partito. Riprova.", "リストを再生できませんでした。もう一度お試しください。"],
    # now playing
    "np.nothing": ["Not playing", "Rien en lecture", "Keine Wiedergabe", "Nada en reproducción", "Nessuna riproduzione", "再生していません"],
    "np.nowPlaying": ["Now playing", "En lecture", "Läuft gerade", "Sonando ahora", "In riproduzione", "再生中"],
    "catalog.covers": ["Covers", "Pochettes", "Cover", "Portadas", "Copertine", "ジャケット"],
    "standby.title": ["The player is in standby", "Le lecteur est en veille", "Der Player ist im Standby", "El reproductor está en espera", "Il lettore è in standby", "プレーヤーはスタンバイ中です"],
    "standby.note": ["Switch it on to play and change its settings.", "Allumez-le pour écouter et modifier ses réglages.", "Schalten Sie ihn ein, um zu hören und Einstellungen zu ändern.", "Enciéndalo para escuchar y cambiar sus ajustes.", "Accendilo per ascoltare e cambiare le impostazioni.", "電源を入れると、再生や設定の変更ができます。"],
    "appicon.title": ["App icon", "Icône de l'app", "App-Symbol", "Icono de la app", "Icona dell'app", "アプリアイコン"],
    "appicon.ember": ["Ember", "Braise", "Glut", "Brasa", "Brace", "エンバー"],
    "appicon.cream": ["Cream", "Crème", "Creme", "Crema", "Crema", "クリーム"],
    "appicon.petrol": ["Petrol", "Bleu pétrole", "Petrol", "Azul petróleo", "Blu petrolio", "ペトロール"],
    "appicon.walnut": ["Walnut", "Noyer", "Nussbaum", "Nogal", "Noce", "ウォールナット"],
    "appicon.forest": ["Forest", "Forêt", "Wald", "Bosque", "Foresta", "フォレスト"],
    "appicon.midnight": ["Midnight Blue", "Bleu nuit", "Mitternachtsblau", "Azul medianoche", "Blu notte", "ミッドナイトブルー"],
    "appicon.burgundy": ["Burgundy", "Bordeaux", "Bordeaux", "Burdeos", "Bordeaux", "バーガンディ"],
    "appicon.graphite": ["Graphite", "Graphite", "Graphit", "Grafito", "Grafite", "グラファイト"],
    "appicon.champagne": ["Champagne", "Champagne", "Champagner", "Champán", "Champagne", "シャンパンゴールド"],
    "appicon.vintage": ["Vintage Hi-Fi", "Hi-fi vintage", "Vintage-HiFi", "Hi-Fi vintage", "Hi-Fi vintage", "ヴィンテージ・ハイファイ"],
    "appicon.night": ["Night (original)", "Nuit (d'origine)", "Nacht (Original)", "Noche (original)", "Notte (originale)", "ナイト（オリジナル）"],
    "display.lists": ["Lists", "Affichage des listes", "Listen", "Listas", "Elenchi", "リストの表示"],
    "display.byAlbum": ["By album", "Par album", "Nach Album", "Por álbum", "Per album", "アルバムごと"],
    "display.byAlbumWithTracks": ["By album, with tracks", "Par album, avec les titres", "Nach Album, mit Titeln", "Por álbum, con las pistas", "Per album, con i brani", "アルバムごと（曲も表示）"],
    "display.byTrack": ["By track", "Par titre", "Nach Titel", "Por pista", "Per brano", "曲ごと"],
    "common.info": ["More information", "Plus d'informations", "Weitere Informationen", "Más información", "Ulteriori informazioni", "詳しい説明"],
    "storage.title": ["Storage", "Stockage", "Speicher", "Almacenamiento", "Archiviazione", "ストレージ"],
    "storage.cap": ["Cover size limit", "Taille maximale des pochettes", "Größe der Cover begrenzen", "Tamaño máximo de las portadas", "Dimensione massima delle copertine", "ジャケットの上限"],
    "storage.cap.note": ["Covers are kept for good, in full definition, and never asked for again. With a limit, the least recently shown are removed first.", "Les pochettes sont gardées pour de bon, en pleine définition, et jamais redemandées. Avec une limite, les moins récemment affichées sont supprimées en premier.", "Cover werden dauerhaft und in voller Auflösung gespeichert und nie erneut abgerufen. Mit einer Grenze werden die am längsten nicht angezeigten zuerst entfernt.", "Las portadas se guardan para siempre, en definición completa, y nunca se vuelven a pedir. Con un límite, se borran primero las mostradas hace más tiempo.", "Le copertine restano salvate per sempre, in piena definizione, e non vengono mai richieste di nuovo. Con un limite, si eliminano prima quelle mostrate meno di recente.", "ジャケットは高解像度のまま保存され、再取得されることはありません。上限を設定すると、表示が古いものから削除されます。"],
    "storage.unlimited": ["Unlimited", "Illimitée", "Unbegrenzt", "Ilimitado", "Illimitata", "無制限"],
    "storage.used": ["Space used", "Espace utilisé", "Belegter Speicher", "Espacio usado", "Spazio usato", "使用容量"],
    "storage.downloadAll": ["Download all now", "Tout télécharger maintenant", "Jetzt alle laden", "Descargar todo ahora", "Scarica tutto ora", "今すぐすべてダウンロード"],
    "storage.downloadAll.note": ["Fetches every cover while the app stays open, one at a time; playback controls still come first.", "Récupère toutes les pochettes tant que l'app reste ouverte, une à la fois ; les commandes de lecture restent prioritaires.", "Lädt alle Cover, solange die App geöffnet bleibt, eines nach dem anderen; die Wiedergabesteuerung hat weiter Vorrang.", "Descarga todas las portadas mientras la app siga abierta, de una en una; los controles de reproducción siguen teniendo prioridad.", "Scarica tutte le copertine finché l'app resta aperta, una alla volta; i comandi di riproduzione hanno sempre la precedenza.", "アプリを開いている間、ジャケットを1枚ずつすべて取得します。再生操作は常に優先されます。"],
    "storage.leaveHint": ["You can leave the app: the download carries on.", "Vous pouvez quitter l'app, le téléchargement continue.", "Sie können die App verlassen, der Download läuft weiter.", "Puede salir de la app: la descarga continúa.", "Puoi uscire dall'app: il download continua.", "アプリを閉じても、ダウンロードは続きます。"],
    "covers.ready.title": ["HAP Revival", "HAP Revival", "HAP Revival", "HAP Revival", "HAP Revival", "HAP Revival"],
    "covers.ready.body": ["All your covers are ready.", "Toutes vos pochettes sont prêtes.", "Alle Ihre Cover sind bereit.", "Todas sus portadas están listas.", "Tutte le tue copertine sono pronte.", "すべてのジャケットの準備ができました。"],
    "storage.paused.standby": ["Player in standby — the download resumes when it is switched on.", "Lecteur en veille — le téléchargement reprendra quand il sera allumé.", "Player im Standby — der Download geht weiter, sobald er eingeschaltet ist.", "Reproductor en espera: la descarga continuará cuando se encienda.", "Lettore in standby: il download riprenderà quando sarà acceso.", "プレーヤーはスタンバイ中です。電源が入るとダウンロードを再開します。"],
    "storage.paused.unreachable": ["Player unreachable — the download resumes when it answers again.", "Lecteur injoignable — le téléchargement reprendra quand il répondra.", "Player nicht erreichbar — der Download geht weiter, sobald er wieder antwortet.", "Reproductor inaccesible: la descarga continuará cuando vuelva a responder.", "Lettore non raggiungibile: il download riprenderà quando risponderà.", "プレーヤーに接続できません。応答があればダウンロードを再開します。"],
    "storage.stop": ["Stop", "Arrêter", "Stoppen", "Detener", "Ferma", "停止"],
    "np.lastPlayed": ["Last played", "Dernière écoute", "Zuletzt gespielt", "Última escucha", "Ultimo ascolto", "最後に再生"],
    "catalog.checking": ["Checking the player for changes…", "Recherche de changements sur le lecteur…", "Änderungen auf dem Player werden gesucht …", "Buscando cambios en el reproductor…", "Ricerca di modifiche sul lettore…", "プレーヤーの変更を確認中…"],
    "np.paused": ["Paused", "En pause", "Pausiert", "En pausa", "In pausa", "一時停止中"],
    "np.playingFrom": ["Playing from", "Lecture depuis", "Wiedergabe von", "Reproduciendo desde", "In riproduzione da", "再生元"],
    "np.readingLibrary": ["Reading your library…", "Lecture de votre bibliothèque…", "Mediathek wird gelesen …", "Leyendo tu biblioteca…", "Lettura della libreria…", "ライブラリを読み込み中…"],
    "np.play": ["Play", "Lecture", "Abspielen", "Reproducir", "Riproduci", "再生"],
    "np.pause": ["Pause", "Pause", "Pause", "Pausa", "Pausa", "一時停止"],
    "np.next": ["Next", "Suivant", "Weiter", "Siguiente", "Successivo", "次へ"],
    "np.previous": ["Previous", "Précédent", "Zurück", "Anterior", "Precedente", "前へ"],
    "np.shuffle": ["Shuffle", "Aléatoire", "Zufallswiedergabe", "Aleatorio", "Casuale", "シャッフル"],
    "np.repeat": ["Repeat", "Répéter", "Wiederholen", "Repetir", "Ripeti", "リピート"],
    "np.favorite": ["Favourite", "Favori", "Favorit", "Favorito", "Preferito", "お気に入り"],
    "np.unfavorite": ["Remove from favourites", "Retirer des favoris", "Aus Favoriten entfernen", "Quitar de favoritos", "Rimuovi dai preferiti", "お気に入りから削除"],
    "np.dislike": ["Mark as disliked", "Marquer « n'aime pas »", "Als „mag ich nicht“ markieren", "Marcar como «no me gusta»", "Segna come «non mi piace»", "低評価にする"],
    "np.undislike": ["Clear dislike", "Retirer « n'aime pas »", "„Mag ich nicht“ entfernen", "Quitar «no me gusta»", "Rimuovi «non mi piace»", "低評価を解除"],
    "np.goToAlbum": ["Go to album", "Voir l'album", "Zum Album", "Ir al álbum", "Vai all'album", "アルバムへ移動"],
    "np.hiRes": ["HI-RES", "HI-RES", "HI-RES", "HI-RES", "HI-RES", "ハイレゾ"],
    "np.position": ["Position", "Position", "Position", "Posición", "Posizione", "再生位置"],
    "source.internal": ["Internal drive", "Disque interne", "Interne Festplatte", "Disco interno", "Disco interno", "内蔵ドライブ"],
    "source.usb": ["USB drive", "Disque USB", "USB-Laufwerk", "Disco USB", "Disco USB", "USBドライブ"],
    # sound (the rest comes from tools/locales)
    "sound.dseeHX": ["DSEE HX", "DSEE HX", "DSEE HX", "DSEE HX", "DSEE HX", "DSEE HX"],
    "sound.bass": ["Bass", "Graves", "Bässe", "Graves", "Bassi", "低音"],
    "sound.treble": ["Treble", "Aigus", "Höhen", "Agudos", "Alti", "高音"],
    "sound.toneBypass": ["Tone control bypass", "Contourner le réglage de tonalité", "Klangregelung umgehen", "Omitir control de tono", "Bypass controllo toni", "トーンコントロールをバイパス"],
    "sound.loading": ["Reading the player's settings…", "Lecture des réglages de la platine…", "Einstellungen werden gelesen …", "Leyendo los ajustes del reproductor…", "Lettura delle impostazioni…", "設定を読み込み中…"],
    "sound.footer": ["These are the player's own settings: they apply whatever plays, from the front panel too.", "Ce sont les réglages de la platine elle-même : ils valent pour tout ce qu'elle lit, façade comprise.", "Das sind die Einstellungen des Players selbst: Sie gelten für alles, was er spielt.", "Son los ajustes del propio reproductor: valen para todo lo que reproduce.", "Sono le impostazioni del lettore stesso: valgono per tutto ciò che riproduce.", "プレーヤー本体の設定です。本体での再生にも適用されます。"],
    "sleep.off": ["Off", "Désactivée", "Aus", "Desactivado", "Disattivato", "オフ"],
    "vol.fixed.short": ["Fixed — set it on your amplifier", "Fixe — réglez-le sur l'ampli", "Fest — am Verstärker einstellen", "Fijo — ajústalo en el amplificador", "Fisso — regolalo sull'amplificatore", "固定 — アンプで調整"],
    "vol.up": ["Volume up", "Monter le volume", "Lauter", "Subir el volumen", "Alza il volume", "音量を上げる"],
    "vol.down": ["Volume down", "Baisser le volume", "Leiser", "Bajar el volumen", "Abbassa il volume", "音量を下げる"],
    "vol.amp": ["Amplifier volume", "Volume de l'amplificateur", "Verstärkerlautstärke", "Volumen del amplificador", "Volume dell'amplificatore", "アンプの音量"],
    "vol.amp.note": ["The player keeps its output fixed. Each tap sends one step, or mute, to your amplifier through the player's Amp Control Settings.", "La platine garde une sortie fixe. Chaque appui envoie un cran, ou la sourdine, à votre amplificateur par les réglages de commande d'ampli de la platine.", "Der Player hält seinen Ausgang fest. Jeder Tipp sendet einen Schritt oder Stummschaltung über die Verstärkersteuerung des Players an Ihren Verstärker.", "El reproductor mantiene su salida fija. Cada toque envía un paso, o el silencio, a su amplificador mediante el control de amplificador del reproductor.", "Il lettore mantiene l'uscita fissa. Ogni tocco invia un passo, o il muto, all'amplificatore tramite il controllo amplificatore del lettore.", "プレーヤーの出力は固定です。タップするたびに、プレーヤーのアンプコントロール設定を通じて1段階の音量変更または消音をアンプに送ります。"],
    "vol.mute": ["Mute", "Sourdine", "Stumm", "Silenciar", "Muto", "消音"],
    # catalogue
    "catalog.title": ["Catalogue", "Catalogue", "Katalog", "Catálogo", "Catalogo", "カタログ"],
    "catalog.reading": ["Reading your library…", "Lecture de votre bibliothèque…", "Mediathek wird gelesen …", "Leyendo tu biblioteca…", "Lettura della libreria…", "ライブラリを読み込み中…"],
    "catalog.reading.playlists": ["Reading your playlists…", "Lecture des listes…", "Playlists werden gelesen …", "Leyendo las listas…", "Lettura delle playlist…", "プレイリストを読み込み中…"],
    "catalog.reading.albums": ["Reading your albums…", "Lecture des albums…", "Alben werden gelesen …", "Leyendo los álbumes…", "Lettura degli album…", "アルバムを読み込み中…"],
    "catalog.reading.artists": ["Reading your artists…", "Lecture des artistes…", "Künstler werden gelesen …", "Leyendo los artistas…", "Lettura degli artisti…", "アーティストを読み込み中…"],
    "catalog.readingShort": ["reading…", "lecture…", "wird gelesen …", "leyendo…", "lettura…", "読み込み中…"],
    "catalog.failedShort": ["not read", "non lu", "nicht gelesen", "sin leer", "non letto", "未読込"],
    "catalog.notIndexed": ["not indexed", "non indexées", "nicht indiziert", "sin indexar", "non indicizzate", "未索引"],
    "catalog.readAt": ["Read", "Lu", "Gelesen", "Leído", "Letto", "読込日時"],
    "catalog.refresh": ["Read the catalogue again", "Relire le catalogue", "Katalog neu lesen", "Volver a leer el catálogo", "Rileggi il catalogo", "カタログを再読込"],
    "catalog.refreshing": ["Reading the catalogue again — a few minutes", "Relecture du catalogue — quelques minutes", "Katalog wird neu gelesen — einige Minuten", "Releyendo el catálogo — unos minutos", "Rilettura del catalogo — qualche minuto", "カタログを再読込中 — 数分かかります"],
    "catalog.footer": ["The player takes a minute or more for each full listing, so the app keeps a copy on this phone and reads it again once a week, or when you ask. Albums, playlists and favourites themselves are always read live.", "La platine met une minute ou plus pour chaque liste complète : l'appli en garde une copie sur ce téléphone et la relit chaque semaine, ou à votre demande. Le contenu des albums, listes et favoris est toujours lu en direct.", "Der Player braucht für jede vollständige Liste eine Minute oder mehr. Die App behält daher eine Kopie auf diesem Telefon und liest sie wöchentlich oder auf Wunsch neu. Inhalte von Alben, Playlists und Favoriten werden immer live gelesen.", "El reproductor tarda un minuto o más en cada lista completa, así que la app guarda una copia en este teléfono y la vuelve a leer cada semana o cuando lo pidas. El contenido de álbumes, listas y favoritos siempre se lee en directo.", "Il lettore impiega un minuto o più per ogni elenco completo: l'app ne tiene una copia su questo telefono e la rilegge ogni settimana o su richiesta. Il contenuto di album, playlist e preferiti è sempre letto dal vivo.", "プレーヤーは全一覧の作成に1分以上かかるため、アプリはこの端末に控えを保存し、週に一度または指示があったときに再読込します。アルバム・プレイリスト・お気に入りの中身は常にその場で読み込みます。"],
    # search
    "search.prompt": ["Artists, albums, tracks", "Artistes, albums, pistes", "Künstler, Alben, Titel", "Artistas, álbumes, pistas", "Artisti, album, tracce", "アーティスト、アルバム、トラック"],
    "search.browse": ["Browse", "Parcourir", "Stöbern", "Explorar", "Sfoglia", "ブラウズ"],
    "search.top": ["Top result", "Meilleur résultat", "Top-Ergebnis", "Mejor resultado", "Risultato principale", "トップ結果"],
    "search.tracks": ["Tracks", "Pistes", "Titel", "Pistas", "Tracce", "トラック"],
    "search.partial": ["Tracks come from your favourites and newest additions until the full index is built (Search tab, below Browse).", "Les pistes viennent de vos favoris et ajouts récents tant que l'index complet n'est pas construit (onglet Rechercher, sous Parcourir).", "Titel stammen aus deinen Favoriten und Neuzugängen, bis der vollständige Index erstellt ist (Tab „Suche“, unter „Stöbern“).", "Las pistas vienen de tus favoritos y novedades hasta que se construya el índice completo (pestaña Buscar, bajo Explorar).", "Le tracce provengono da preferiti e novità finché non è pronto l'indice completo (scheda Cerca, sotto Sfoglia).", "完全な索引を作成するまで、トラックはお気に入りと新規追加からのみ検索されます（検索タブ、ブラウズの下）。"],
    "search.noResults.hint": ["Check the spelling, or try fewer words.", "Vérifiez l'orthographe ou essayez moins de mots.", "Prüfe die Schreibweise oder versuche weniger Wörter.", "Revisa la ortografía o prueba con menos palabras.", "Controlla l'ortografia o prova con meno parole.", "綴りを確認するか、語数を減らしてください。"],
    "search.noResults.hintIndex": ["Artists and albums are searched now; tracks once the full index is built.", "Artistes et albums sont cherchés dès maintenant ; les pistes, une fois l'index complet construit.", "Künstler und Alben werden schon durchsucht, Titel erst nach dem vollständigen Index.", "Artistas y álbumes ya se buscan; las pistas, cuando esté el índice completo.", "Artisti e album sono già cercati; le tracce, una volta pronto l'indice completo.", "アーティストとアルバムは検索できます。トラックは完全な索引の作成後に検索できます。"],
    "search.index.title": ["Full search index", "Index de recherche complet", "Vollständiger Suchindex", "Índice de búsqueda completo", "Indice di ricerca completo", "完全な検索索引"],
    "search.index.start": ["Build it now", "Le construire maintenant", "Jetzt erstellen", "Crearlo ahora", "Crealo ora", "今すぐ作成"],
    "search.index.rebuild": ["Build again", "Reconstruire", "Neu erstellen", "Volver a crear", "Ricrea", "再作成"],
    "search.index.cost": ["The player has no search of its own, so the app reads every track once. On a large library that takes over an hour, and the player answers slowly meanwhile. Keep the app open.", "La platine n'a pas de recherche : l'appli lit chaque piste une fois. Sur une grande bibliothèque, comptez plus d'une heure, pendant laquelle la platine répond lentement. Gardez l'appli ouverte.", "Der Player hat keine eigene Suche, deshalb liest die App jeden Titel einmal. Bei einer großen Mediathek dauert das über eine Stunde, und der Player reagiert währenddessen langsam. Lass die App geöffnet.", "El reproductor no tiene búsqueda propia, así que la app lee cada pista una vez. En una biblioteca grande tarda más de una hora y el reproductor responde lento mientras tanto. Mantén la app abierta.", "Il lettore non ha una ricerca propria: l'app legge ogni traccia una volta. Su una libreria grande ci vuole più di un'ora, durante la quale il lettore risponde lentamente. Tieni l'app aperta.", "プレーヤーには検索機能がないため、アプリが全トラックを一度読み込みます。大きなライブラリでは1時間以上かかり、その間プレーヤーの応答が遅くなります。アプリを開いたままにしてください。"],
    # connection
    "conn.live": ["Live updates", "Mises à jour en direct", "Live-Updates", "Actualización en directo", "Aggiornamenti in tempo reale", "リアルタイム更新"],
    "conn.state.connected": ["Connected", "Connectée", "Verbunden", "Conectado", "Connesso", "接続済み"],
    "conn.state.connecting": ["Connecting…", "Connexion…", "Verbinde …", "Conectando…", "Connessione…", "接続中…"],
    "conn.state.standby": ["Connected · standby", "Connectée · en veille", "Verbunden · Standby", "Conectado · en espera", "Connesso · standby", "接続済み · スタンバイ"],
    "conn.switch": ["Switch", "Changer", "Wechseln", "Cambiar", "Cambia", "切替"],
    "conn.retry": ["Try again", "Réessayer", "Erneut versuchen", "Reintentar", "Riprova", "再試行"],
    "conn.change": ["Change player", "Changer de platine", "Player wechseln", "Cambiar reproductor", "Cambia lettore", "プレーヤー変更"],
    "conn.forget.confirm": ["Disconnect from this player and choose another?", "Se déconnecter de cette platine et en choisir une autre ?", "Von diesem Player trennen und einen anderen wählen?", "¿Desconectar de este reproductor y elegir otro?", "Disconnettersi da questo lettore e sceglierne un altro?", "このプレーヤーとの接続を解除して、別のプレーヤーを選びますか？"],
    "conn.unreachable.short": ["Player not answering", "La platine ne répond pas", "Player antwortet nicht", "El reproductor no responde", "Il lettore non risponde", "プレーヤーが応答しません"],
    "conn.unreachable.title": ["Can't reach the player", "Platine injoignable", "Player nicht erreichbar", "No se puede contactar con el reproductor", "Impossibile raggiungere il lettore", "プレーヤーに接続できません"],
    "connect.searching": ["Looking for your player…", "Recherche de votre chaîne…", "Suche nach deinem Player …", "Buscando tu reproductor…", "Ricerca del tuo lettore…", "プレーヤーを検索中…"],
    "connect.none": ["No player found.", "Aucune chaîne trouvée.", "Kein Player gefunden.", "No se encontró ningún reproductor.", "Nessun lettore trovato.", "プレーヤーが見つかりません。"],
    "connect.noneHint": ["Is it on, on the same Wi-Fi?", "Est-elle allumée, sur le même Wi-Fi ?", "Ist er an und im selben WLAN?", "¿Está encendido y en la misma Wi-Fi?", "È acceso e sulla stessa Wi-Fi?", "電源が入っていて、同じWi-Fiに接続されていますか？"],
    "connect.more": ["Other options", "Autres options", "Weitere Optionen", "Otras opciones", "Altre opzioni", "その他のオプション"],
    "artist.photoCredit %@ %@": ["Photo: %1$@ (%2$@) · Wikimedia Commons", "Photo : %1$@ (%2$@) · Wikimedia Commons", "Foto: %1$@ (%2$@) · Wikimedia Commons", "Foto: %1$@ (%2$@) · Wikimedia Commons", "Foto: %1$@ (%2$@) · Wikimedia Commons", "写真：%1$@（%2$@）· Wikimedia Commons"],
    "connect.searchAgain": ["Search again", "Chercher à nouveau", "Erneut suchen", "Buscar de nuevo", "Cerca di nuovo", "再検索"],
    "connect.manual": ["Its address", "Son adresse", "Seine Adresse", "Su dirección", "Il suo indirizzo", "アドレス"],
    "connect.manual.placeholder": ["192.168.1.28", "192.168.1.28", "192.168.1.28", "192.168.1.28", "192.168.1.28", "192.168.1.28"],
    # power, player, app, about
    "power.standby": ["Standby", "Veille", "Standby", "En espera", "Standby", "スタンバイ"],
    "power.wake": ["Switch on", "Allumer", "Einschalten", "Encender", "Accendi", "電源を入れる"],
    "app.title": ["This app", "Cette appli", "Diese App", "Esta app", "Questa app", "このアプリ"],
    "lockscreen.title": ["Lock screen controls", "Commandes sur l'écran verrouillé", "Steuerung auf dem Sperrbildschirm", "Controles en la pantalla bloqueada", "Controlli sulla schermata di blocco", "ロック画面での操作"],
    "lockscreen.footer": ["Shows the HAP on the lock screen and in Control Center. To do that iOS needs the app to hold a silent audio session, which pauses other audio on this phone and uses a little battery.", "Affiche le HAP sur l'écran verrouillé et dans le Centre de contrôle. Pour cela, iOS demande à l'appli de garder une session audio silencieuse, qui met en pause les autres sons du téléphone et consomme un peu de batterie.", "Zeigt den HAP auf dem Sperrbildschirm und im Kontrollzentrum. Dafür muss die App eine stille Audiositzung halten; andere Audiowiedergabe auf dem Telefon pausiert, und es kostet etwas Akku.", "Muestra el HAP en la pantalla bloqueada y en el Centro de control. Para ello iOS exige que la app mantenga una sesión de audio silenciosa, que pausa el resto del audio del teléfono y gasta algo de batería.", "Mostra l'HAP sulla schermata di blocco e nel Centro di Controllo. Per farlo iOS richiede che l'app tenga una sessione audio silenziosa, che mette in pausa l'altro audio del telefono e consuma un po' di batteria.", "ロック画面とコントロールセンターにHAPを表示します。そのためiOSでは無音のオーディオセッションを保持する必要があり、端末の他の音声は停止し、バッテリーを少し消費します。"],
    "about.version": ["Version", "Version", "Version", "Versión", "Versione", "バージョン"],
    "about.project": ["HAP-Revival on GitHub", "HAP-Revival sur GitHub", "HAP-Revival auf GitHub", "HAP-Revival en GitHub", "HAP-Revival su GitHub", "GitHubのHAP-Revival"],
    "about.body": ["Open-source tools that keep the Sony HAP-Z1ES and HAP-S1 working after Sony's app. Not affiliated with Sony.", "Des outils libres pour que les Sony HAP-Z1ES et HAP-S1 continuent de vivre après l'appli de Sony. Sans lien avec Sony.", "Freie Werkzeuge, die den Sony HAP-Z1ES und HAP-S1 nach dem Ende der Sony-App am Leben halten. Nicht mit Sony verbunden.", "Herramientas libres para que los Sony HAP-Z1ES y HAP-S1 sigan funcionando tras la app de Sony. Sin relación con Sony.", "Strumenti liberi per mantenere in vita i Sony HAP-Z1ES e HAP-S1 dopo l'app di Sony. Non affiliato a Sony.", "SonyのアプリなきあともSony HAP-Z1ES／HAP-S1を使い続けるためのオープンソースツール。Sonyとは無関係です。"],
    # errors: one plain sentence per kind (UserFacingError); the technical text stays under "Details"
    "error.details": ["Details", "Détails", "Details", "Detalles", "Dettagli", "詳細"],
    "error.timeout": ["The player isn't answering. Check it's switched on and on the same Wi-Fi.", "La platine ne répond pas. Vérifiez qu'elle est allumée et sur le même Wi-Fi.", "Der Player antwortet nicht. Prüfe, ob er eingeschaltet und im selben WLAN ist.", "El reproductor no responde. Comprueba que está encendido y en la misma Wi-Fi.", "Il lettore non risponde. Verifica che sia acceso e sulla stessa Wi-Fi.", "プレーヤーが応答しません。電源と、同じWi-Fiに接続されているかを確認してください。"],
    "error.refused": ["The player turned the connection down. It may still be starting up: wait a minute and try again.", "La platine a refusé la connexion. Elle démarre peut-être encore : attendez une minute et réessayez.", "Der Player hat die Verbindung abgelehnt. Vielleicht startet er noch: Warte eine Minute und versuche es erneut.", "El reproductor rechazó la conexión. Puede que aún esté arrancando: espera un minuto e inténtalo otra vez.", "Il lettore ha rifiutato la connessione. Forse si sta ancora avviando: attendi un minuto e riprova.", "プレーヤーが接続を拒否しました。起動中の可能性があります。1分ほど待ってからもう一度お試しください。"],
    "error.noNetwork": ["This device isn't on Wi-Fi. Join the same Wi-Fi as the player.", "Cet appareil n'est pas connecté au Wi-Fi. Rejoignez le même Wi-Fi que la platine.", "Dieses Gerät ist nicht im WLAN. Verbinde es mit demselben WLAN wie den Player.", "Este dispositivo no está en una Wi-Fi. Conéctalo a la misma Wi-Fi que el reproductor.", "Questo dispositivo non è connesso alla Wi-Fi. Collegalo alla stessa Wi-Fi del lettore.", "この端末はWi-Fiに接続されていません。プレーヤーと同じWi-Fiに接続してください。"],
    "error.localNetworkDenied": ["HAP Revival isn't allowed on your local network. Turn it on in Settings › Privacy & Security › Local Network.", "HAP Revival n'a pas accès au réseau local. Activez-le dans Réglages › Confidentialité et sécurité › Réseau local.", "HAP Revival darf nicht ins lokale Netzwerk. Erlaube es unter Einstellungen › Datenschutz & Sicherheit › Lokales Netzwerk.", "HAP Revival no tiene acceso a la red local. Actívalo en Ajustes › Privacidad y seguridad › Red local.", "HAP Revival non ha accesso alla rete locale. Attivalo in Impostazioni › Privacy e sicurezza › Rete locale.", "HAP Revivalにローカルネットワークへのアクセスが許可されていません。設定 › プライバシーとセキュリティ › ローカルネットワーク でオンにしてください。"],
    "error.busy": ["The player is busy. Wait a few seconds and try again.", "La platine est occupée. Attendez quelques secondes et réessayez.", "Der Player ist beschäftigt. Warte ein paar Sekunden und versuche es erneut.", "El reproductor está ocupado. Espera unos segundos e inténtalo otra vez.", "Il lettore è occupato. Attendi qualche secondo e riprova.", "プレーヤーが処理中です。数秒待ってからもう一度お試しください。"],
    "error.stalePlaylist": ["The playlist changed on the player. It has been reloaded, try again.", "La liste a changé sur la platine. Elle a été rechargée, réessayez.", "Die Playlist hat sich auf dem Player geändert. Sie wurde neu geladen, versuche es erneut.", "La lista cambió en el reproductor. Se ha vuelto a cargar, inténtalo otra vez.", "La playlist è cambiata sul lettore. È stata ricaricata, riprova.", "プレーヤー側でプレイリストが変わりました。読み込み直したので、もう一度お試しください。"],
    "error.notFound": ["The player no longer has this. Go back and refresh the list.", "La platine ne l'a plus. Revenez en arrière et actualisez la liste.", "Der Player hat das nicht mehr. Geh zurück und aktualisiere die Liste.", "El reproductor ya no lo tiene. Vuelve atrás y actualiza la lista.", "Il lettore non lo ha più. Torna indietro e aggiorna l'elenco.", "プレーヤーにこの項目はもうありません。戻って一覧を更新してください。"],
    "error.unknown": ["Something went wrong with the player. Please try again.", "Un problème est survenu avec la platine. Réessayez.", "Mit dem Player ist etwas schiefgelaufen. Bitte versuche es erneut.", "Algo salió mal con el reproductor. Inténtalo otra vez.", "Qualcosa è andato storto con il lettore. Riprova.", "プレーヤーで問題が発生しました。もう一度お試しください。"],
    "error.couldNotRead": ["Couldn't read this from the player", "Impossible de lire ceci sur la platine", "Konnte das nicht vom Player lesen", "No se pudo leer del reproductor", "Impossibile leggerlo dal lettore", "プレーヤーから読み込めませんでした"],
}

# Format keys: key -> [en, fr, de, es, it, ja]; positional specifiers.
FORMATS = {
    "catalog.progress %lld %lld": ["%1$lld of %2$lld read…", "%1$lld sur %2$lld lus…", "%1$lld von %2$lld gelesen …", "%1$lld de %2$lld leídos…", "%1$lld di %2$lld letti…", "%2$lld件中%1$lld件を読込済み…"],
    "catalog.retrying %lld %lld": ["Still waiting on the player — attempt %1$lld, allowing %2$lld s", "La platine est lente — essai %1$lld, jusqu'à %2$lld s", "Der Player ist langsam — Versuch %1$lld, bis zu %2$lld s", "El reproductor va lento — intento %1$lld, hasta %2$lld s", "Il lettore è lento — tentativo %1$lld, fino a %2$lld s", "プレーヤーの応答待ち — %1$lld回目、最大%2$lld秒"],
    "conn.connecting %@": ["Connecting to %@…", "Connexion à %@…", "Verbinde mit %@ …", "Conectando con %@…", "Connessione a %@…", "%@に接続中…"],
    "conn.unreachable %@": ["%@ not answering", "%@ ne répond pas", "%@ antwortet nicht", "%@ no responde", "%@ non risponde", "%@が応答しません"],
    "conn.standby %@": ["%@ · standby", "%@ · en veille", "%@ · Standby", "%@ · en espera", "%@ · standby", "%@ · スタンバイ"],
    "connect.manual.failed %@": ["No HAP answered at %@.", "Aucun HAP n'a répondu à l'adresse %@.", "Unter %@ hat kein HAP geantwortet.", "Ningún HAP respondió en %@.", "Nessun HAP ha risposto a %@.", "%@ でHAPが応答しませんでした。"],
    "np.queuePosition %lld %lld": ["%1$lld of %2$lld", "%1$lld sur %2$lld", "%1$lld von %2$lld", "%1$lld de %2$lld", "%1$lld di %2$lld", "%2$lld曲中%1$lld曲目"],
    "player.firmware %@": ["firmware %@", "micrologiciel %@", "Firmware %@", "firmware %@", "firmware %@", "ファームウェア %@"],
    "playlist.adding %lld %lld": ["Adding %1$lld of %2$lld…", "Ajout %1$lld sur %2$lld…", "Füge %1$lld von %2$lld hinzu …", "Añadiendo %1$lld de %2$lld…", "Aggiunta %1$lld di %2$lld…", "%2$lld曲中%1$lld曲を追加中…"],
    "playlist.created %@": ["“%@” created", "« %@ » créée", "„%@“ angelegt", "«%@» creada", "«%@» creata", "「%@」を作成しました"],
    "playlist.delete.confirm %@": ["Delete “%@” from the player?", "Supprimer « %@ » de la platine ?", "„%@“ vom Player löschen?", "¿Eliminar «%@» del reproductor?", "Eliminare «%@» dal lettore?", "「%@」をプレーヤーから削除しますか？"],
    "search.index.failed %@": ["The index could not be built. %@", "L'index n'a pas pu être construit. %@", "Der Index konnte nicht erstellt werden. %@", "No se pudo crear el índice. %@", "Impossibile creare l'indice. %@", "索引を作成できませんでした。%@"],
    "search.index.ready %lld %@": ["%1$lld tracks indexed, %2$@.", "%1$lld pistes indexées, %2$@.", "%1$lld Titel indiziert, %2$@.", "%1$lld pistas indexadas, %2$@.", "%1$lld tracce indicizzate, %2$@.", "%1$lld曲を索引済み（%2$@）。"],
    "search.noResults %@": ["Nothing found for “%@”", "Rien trouvé pour « %@ »", "Nichts gefunden für „%@“", "No se encontró nada para «%@»", "Nessun risultato per «%@»", "「%@」は見つかりませんでした"],
    "sleep.minutes %lld": ["%lld min", "%lld min", "%lld Min.", "%lld min", "%lld min", "%lld分"],
}

# Plural keys: key -> {lang: (one, other)}
PLURALS = {
    "lib.trackCount %lld": {
        "en": ("%lld track", "%lld tracks"), "fr": ("%lld piste", "%lld pistes"), "de": ("%lld Titel", "%lld Titel"),
        "es": ("%lld pista", "%lld pistas"), "it": ("%lld traccia", "%lld tracce"), "ja": (None, "%lld曲"),
    },
    "playlist.added %lld": {
        "en": ("Added %lld track", "Added %lld tracks"), "fr": ("%lld piste ajoutée", "%lld pistes ajoutées"),
        "de": ("%lld Titel hinzugefügt", "%lld Titel hinzugefügt"), "es": ("%lld pista añadida", "%lld pistas añadidas"),
        "it": ("%lld traccia aggiunta", "%lld tracce aggiunte"), "ja": (None, "%lld曲を追加しました"),
    },
}

INFOPLIST = {
    "CFBundleDisplayName": ["HAP Revival"] * 6,
    "NSLocalNetworkUsageDescription": [
        "HAP Revival talks to your Sony HAP player on your home network to show what is playing, browse your music and control playback.",
        "HAP Revival communique avec votre platine Sony HAP sur votre réseau domestique pour afficher la lecture en cours, parcourir votre musique et piloter la lecture.",
        "HAP Revival verbindet sich in deinem Heimnetz mit deinem Sony-HAP-Player, um die aktuelle Wiedergabe anzuzeigen, deine Musik zu durchsuchen und sie zu steuern.",
        "HAP Revival se comunica con tu reproductor Sony HAP en tu red doméstica para mostrar lo que suena, explorar tu música y controlar la reproducción.",
        "HAP Revival comunica con il tuo lettore Sony HAP sulla rete di casa per mostrare cosa è in riproduzione, sfogliare la musica e controllare la riproduzione.",
        "HAP Revivalは、再生中の曲の表示、音楽の閲覧、再生操作のために、ホームネットワーク上のSony HAPプレーヤーと通信します。",
    ],
}


from sound_strings import SOUND  # noqa: E402  (Tools/sound_strings.py)

# Added with the library download, themes and the language picker. key -> [en, fr, de, es, it, ja]
NEW = {
    "theme.ember": ["Ember", "Braise", "Glut", "Brasa", "Brace", "エンバー"],
    "theme.deepBlack": ["Deep Black", "Noir profond", "Tiefschwarz", "Negro profundo", "Nero profondo", "ディープブラック"],
    "theme.graphite": ["Graphite", "Graphite", "Graphit", "Grafito", "Grafite", "グラファイト"],
    "theme.midnight": ["Midnight Blue", "Bleu nuit", "Mitternachtsblau", "Azul medianoche", "Blu notte", "ミッドナイトブルー"],
    "theme.walnut": ["Walnut", "Noyer", "Nussbaum", "Nogal", "Noce", "ウォールナット"],
    "theme.vintage": ["Vintage Hi-Fi", "Hi-fi vintage", "Vintage-HiFi", "Hi-Fi vintage", "Hi-Fi vintage", "ヴィンテージ・ハイファイ"],
    "theme.champagne": ["Champagne", "Champagne", "Champagner", "Champán", "Champagne", "シャンパンゴールド"],
    "theme.forest": ["Forest", "Forêt", "Wald", "Bosque", "Foresta", "フォレスト"],
    "theme.burgundy": ["Burgundy", "Bordeaux", "Bordeaux", "Burdeos", "Bordeaux", "バーガンディ"],
    "theme.paper": ["Paper", "Papier", "Papier", "Papel", "Carta", "ペーパー"],
    "theme.daylight": ["Daylight", "Plein jour", "Tageslicht", "Luz de día", "Luce del giorno", "デイライト"],
    "theme.contrast": ["High Contrast", "Contraste élevé", "Hoher Kontrast", "Alto contraste", "Contrasto elevato", "ハイコントラスト"],
    "theme.album": ["Album Colour", "Couleur de l'album", "Albumfarbe", "Color del álbum", "Colore dell'album", "アルバムカラー"],
    "appearance.title": ["Appearance", "Apparence", "Darstellung", "Apariencia", "Aspetto", "外観"],
    "appearance.section": ["Display", "Affichage", "Anzeige", "Pantalla", "Visualizzazione", "表示"],
    "appearance.followSystem": ["Follow light and dark mode", "Suivre le mode clair ou sombre", "Hellem und dunklem Modus folgen", "Seguir el modo claro u oscuro", "Segui la modalità chiara o scura", "ライト／ダークモードに合わせる"],
    "appearance.followSystem.note": ["A light theme by day, your dark theme at night, as the iPhone switches.", "Un thème clair le jour, votre thème sombre le soir, au rythme de l'iPhone.", "Tagsüber ein helles Design, abends Ihr dunkles – so wie das iPhone umschaltet.", "Un tema claro de día y su tema oscuro de noche, según cambie el iPhone.", "Un tema chiaro di giorno e il tuo tema scuro di sera, come l'iPhone.", "iPhoneの切り替えに合わせ、昼はライトテーマ、夜は選んだダークテーマになります。"],
    "appearance.album.note": ["Album Colour takes its tones from the cover of the album playing.", "Couleur de l'album reprend les teintes de la pochette en cours de lecture.", "Albumfarbe übernimmt die Töne des Covers, das gerade läuft.", "Color del álbum toma los tonos de la portada que suena.", "Colore dell'album riprende i toni della copertina in riproduzione.", "アルバムカラーは、再生中のアルバムのジャケットから色を取ります。"],
    "language.title": ["Language", "Langue", "Sprache", "Idioma", "Lingua", "言語"],
    "language.system": ["iPhone language", "Langue de l'iPhone", "iPhone-Sprache", "Idioma del iPhone", "Lingua dell'iPhone", "iPhoneの言語"],
    "language.restart": ["The new language applies the next time HAP Revival opens.", "La nouvelle langue s'applique à la prochaine ouverture de HAP Revival.", "Die neue Sprache gilt ab dem nächsten Start von HAP Revival.", "El nuevo idioma se aplicará la próxima vez que abra HAP Revival.", "La nuova lingua si applica alla prossima apertura di HAP Revival.", "新しい言語は、次にHAP Revivalを開いたときに反映されます。"],
    "discovery.title": ["Getting to know your library", "Découverte de votre bibliothèque", "Ihre Musiksammlung wird eingelesen", "Conociendo su biblioteca", "Scoperta della tua libreria", "ライブラリを読み込んでいます"],
    "discovery.indexing": ["Preparing…", "Préparation…", "Vorbereitung …", "Preparando…", "Preparazione…", "準備中…"],
    "discovery.failed": ["The library could not be read", "La bibliothèque n'a pas pu être lue", "Die Sammlung konnte nicht gelesen werden", "No se pudo leer la biblioteca", "Impossibile leggere la libreria", "ライブラリを読み込めませんでした"],
    "discovery.ready": ["Everything opens instantly from now on.", "Tout s'ouvre désormais instantanément.", "Ab jetzt öffnet sich alles sofort.", "A partir de ahora, todo se abre al instante.", "D'ora in poi tutto si apre all'istante.", "これからは、すべてがすぐに開きます。"],
    "discovery.usable": ["You can play and browse meanwhile.", "Vous pouvez écouter et parcourir pendant ce temps.", "Sie können währenddessen hören und stöbern.", "Mientras tanto puede escuchar y explorar.", "Nel frattempo puoi ascoltare e sfogliare.", "その間も再生や閲覧ができます。"],
    "discovery.connecting": ["Connecting to the player…", "Connexion au lecteur…", "Verbindung zum Player …", "Conectando con el reproductor…", "Connessione al lettore…", "プレーヤーに接続中…"],
    "discovery.preparing": ["The player is preparing your library…", "Le lecteur prépare votre bibliothèque…", "Der Player bereitet Ihre Sammlung vor …", "El reproductor está preparando su biblioteca…", "Il lettore sta preparando la tua libreria…", "プレーヤーがライブラリを準備しています…"],
    "catalog.footer.database": ["The player's own library database, kept on this iPhone and updated with its latest changes.", "La base de bibliothèque de la platine, conservée sur cet iPhone et mise à jour avec ses dernières modifications.", "Die Bibliotheksdatenbank des Players, auf diesem iPhone gespeichert und mit seinen letzten Änderungen aktualisiert.", "La base de datos de la biblioteca del reproductor, guardada en este iPhone y actualizada con sus últimos cambios.", "Il database della libreria del lettore, conservato su questo iPhone e aggiornato con le ultime modifiche.", "プレーヤーのライブラリデータベースをこのiPhoneに保存し、最新の変更を反映しています。"],
    "home.mostPlayed": ["Most Played", "Les plus écoutés", "Meistgespielt", "Lo más escuchado", "I più ascoltati", "よく再生した曲"],
}

NEW_FORMATS = {
    "catalog.coversReady %lld %lld": ["%1$lld / %2$lld ready", "%1$lld / %2$lld prêtes", "%1$lld / %2$lld bereit", "%1$lld / %2$lld listas", "%1$lld / %2$lld pronte", "%1$lld / %2$lld 準備済み"],
    "discovery.percent %lld": ["Downloading · %lld %%", "Téléchargement · %lld %%", "Download · %lld %%", "Descargando · %lld %%", "Download · %lld %%", "ダウンロード中・%lld%%"],
    "discovery.done %lld %lld %lld": ["%1$lld albums · %2$lld artists · %3$lld tracks", "%1$lld albums · %2$lld artistes · %3$lld pistes", "%1$lld Alben · %2$lld Interpreten · %3$lld Titel", "%1$lld álbumes · %2$lld artistas · %3$lld pistas", "%1$lld album · %2$lld artisti · %3$lld tracce", "%1$lldアルバム・%2$lldアーティスト・%3$lld曲"],
}

NEW_PLURALS = {
    "catalog.newAlbums %lld": {
        "en": ("%lld new album", "%lld new albums"), "fr": ("%lld nouvel album", "%lld nouveaux albums"),
        "de": ("%lld neues Album", "%lld neue Alben"), "es": ("%lld álbum nuevo", "%lld álbumes nuevos"),
        "it": ("%lld nuovo album", "%lld nuovi album"), "ja": (None, "新しいアルバム%lld枚"),
    },
}


# The built-in demo player and the App Store update check. key -> [en, fr, de, es, it, ja]
DEMO_AND_UPDATES = {
    "demo.title": ["No player at hand?", "Pas de lecteur sous la main ?", "Kein Player zur Hand?", "¿No tiene un reproductor a mano?", "Nessun lettore a portata di mano?", "プレーヤーがお手元にありませんか？"],
    "demo.try": ["Try without a player (demo)", "Essayer sans lecteur (démo)", "Ohne Player ausprobieren (Demo)", "Probar sin reproductor (demo)", "Prova senza lettore (demo)", "プレーヤーなしで試す（デモ）"],
    "demo.hint": ["A simulated player with an invented library shows every feature. Nothing goes over the network.", "Un lecteur simulé, avec une bibliothèque inventée, montre toutes les fonctions. Rien ne passe par le réseau.", "Ein simulierter Player mit einer erfundenen Sammlung zeigt alle Funktionen. Nichts geht über das Netzwerk.", "Un reproductor simulado con una biblioteca inventada muestra todas las funciones. Nada pasa por la red.", "Un lettore simulato con una libreria inventata mostra tutte le funzioni. Nulla passa dalla rete.", "架空のライブラリを持つ模擬プレーヤーで、すべての機能を試せます。ネットワークには何も送信しません。"],
    "demo.bar": ["Demo mode — simulated player", "Mode démo — lecteur simulé", "Demomodus — simulierter Player", "Modo demo — reproductor simulado", "Modalità demo — lettore simulato", "デモモード — 模擬プレーヤー"],
    "demo.quit": ["Quit demo", "Quitter la démo", "Demo beenden", "Salir de la demo", "Esci dalla demo", "デモを終了"],
    "demo.playerNote": ["Demo player, simulated in the app", "Lecteur de démonstration, simulé dans l'appli", "Demo-Player, in der App simuliert", "Reproductor de demostración, simulado en la app", "Lettore dimostrativo, simulato nell'app", "アプリ内で模擬したデモ用プレーヤー"],
    "update.section": ["Updates", "Mises à jour", "Updates", "Actualizaciones", "Aggiornamenti", "アップデート"],
    "update.installed": ["Installed version", "Version installée", "Installierte Version", "Versión instalada", "Versione installata", "インストール済みのバージョン"],
    "update.check": ["Check for updates", "Vérifier les mises à jour", "Nach Updates suchen", "Buscar actualizaciones", "Cerca aggiornamenti", "アップデートを確認"],
    "update.upToDate": ["Up to date", "À jour", "Aktuell", "Actualizada", "Aggiornata", "最新です"],
    "update.notPublished": ["Not on the App Store yet", "Pas encore sur l'App Store", "Noch nicht im App Store", "Aún no está en el App Store", "Non ancora sull'App Store", "まだApp Storeにありません"],
    "update.failed": ["Could not check", "Vérification impossible", "Prüfung nicht möglich", "No se pudo comprobar", "Verifica non riuscita", "確認できませんでした"],
    "update.available": ["Update available", "Mise à jour disponible", "Update verfügbar", "Actualización disponible", "Aggiornamento disponibile", "アップデートがあります"],
    "update.install": ["Install", "Installer", "Installieren", "Instalar", "Installa", "インストール"],
    "update.testflight": ["Updates via TestFlight", "Mises à jour par TestFlight", "Updates über TestFlight", "Actualizaciones por TestFlight", "Aggiornamenti tramite TestFlight", "TestFlightでアップデート"],
    "update.testflight.note": ["This copy comes from TestFlight: new builds arrive in the TestFlight app.", "Cette copie vient de TestFlight : les nouvelles versions arrivent dans l'appli TestFlight.", "Diese Kopie stammt aus TestFlight: Neue Versionen kommen über die TestFlight-App.", "Esta copia procede de TestFlight: las nuevas versiones llegan en la app TestFlight.", "Questa copia viene da TestFlight: le nuove versioni arrivano nell'app TestFlight.", "このアプリはTestFlightから入手したものです。新しいビルドはTestFlightアプリに届きます。"],
    "update.openTestFlight": ["Open", "Ouvrir", "Öffnen", "Abrir", "Apri", "開く"],
    "update.note": ["Once a day, HAP Revival asks the App Store whether a newer version exists, sending only the app's identifier and a country code. An app cannot update itself on iOS: Install opens the App Store page, and iOS's automatic updates do the rest.", "Une fois par jour, HAP Revival demande à l'App Store s'il existe une version plus récente, en n'envoyant que l'identifiant de l'appli et un code pays. Sur iOS, une appli ne peut pas se mettre à jour toute seule : Installer ouvre sa page sur l'App Store, et les mises à jour automatiques d'iOS font le reste.", "Einmal am Tag fragt HAP Revival den App Store, ob es eine neuere Version gibt, und sendet dabei nur die Kennung der App und einen Ländercode. Unter iOS kann sich eine App nicht selbst aktualisieren: Installieren öffnet ihre Seite im App Store, die automatischen Updates von iOS erledigen den Rest.", "Una vez al día, HAP Revival pregunta al App Store si hay una versión más reciente, enviando solo el identificador de la app y un código de país. En iOS una app no puede actualizarse sola: Instalar abre su página en el App Store y las actualizaciones automáticas de iOS hacen el resto.", "Una volta al giorno HAP Revival chiede all'App Store se esiste una versione più recente, inviando solo l'identificativo dell'app e un codice paese. Su iOS un'app non può aggiornarsi da sola: Installa apre la sua pagina sull'App Store e gli aggiornamenti automatici di iOS fanno il resto.", "HAP Revivalは1日に1回、新しいバージョンがあるかをApp Storeに問い合わせます。送るのはアプリの識別子と国コードだけです。iOSではアプリが自分自身をアップデートすることはできません。「インストール」でApp Storeのページが開き、あとはiOSの自動アップデートが行います。"],
}

DEMO_AND_UPDATES_FORMATS = {
    "demo.chip %@": ["%@ · demo", "%@ · démo", "%@ · Demo", "%@ · demo", "%@ · demo", "%@・デモ"],
    "update.version %@": ["Version %@ on the App Store", "Version %@ sur l'App Store", "Version %@ im App Store", "Versión %@ en el App Store", "Versione %@ sull'App Store", "App Storeにバージョン%@があります"],
}


def unit(value):
    return {"stringUnit": {"state": "translated", "value": value}}


def specifiers(text):
    """The format specifiers of a string as (position, type), whatever order they appear in."""
    found = re.findall(r"%(?:(\d+)\$)?(lld|@|%)", text)
    args = [(pos, kind) for pos, kind in found if kind != "%"]
    return sorted((int(pos or i), kind) for i, (pos, kind) in enumerate(args, 1))


def add_translated(strings, language, translations):
    """Add one language kept in Tools/<language>.json. Every string is required.

    A plural string takes one value per category of PLURAL_CATEGORIES: a plain
    string when the language only has "other", else an object keyed by category.
    """
    missing = strings.keys() - translations.keys()
    if missing:
        raise ValueError(f"Missing {language} translations: {sorted(missing)}")
    categories = PLURAL_CATEGORIES[language]
    for key, entry in strings.items():
        locs = entry["localizations"]
        english = locs["en"]
        plural = "variations" in english
        value = translations[key]
        if plural and categories == ("other",) and isinstance(value, str):
            value = {"other": value}
        forms = value if plural else {"": value}
        if plural and (not isinstance(forms, dict) or set(forms) != set(categories)):
            raise ValueError(f"{language} {key}: needs the plural forms {categories}")
        source = english["variations"]["plural"]["other"] if plural else english
        expected = specifiers(source["stringUnit"]["value"])
        for text in forms.values():
            if not isinstance(text, str) or specifiers(text) != expected:
                raise ValueError(f"{language} {key}: placeholders differ from English: {text!r}")
        if plural:
            locs[language] = {"variations": {"plural": {c: unit(forms[c]) for c in categories}}}
        else:
            locs[language] = unit(value)


def main():
    extra = {l: json.loads((HERE / f"{l}.json").read_text(encoding="utf-8")) for l in PLURAL_CATEGORIES}
    strings = {}
    for key, web_key in BORROWED.items():
        strings[key] = {"localizations": {l: unit(LOCALES[l][web_key]) for l in LANGS}}
    for key, values in {**OWN, **FORMATS, **NEW, **NEW_FORMATS, **SOUND, **DEMO_AND_UPDATES, **DEMO_AND_UPDATES_FORMATS}.items():
        assert len(values) == 6, key
        strings[key] = {"localizations": {l: unit(v) for l, v in zip(LANGS, values)}}
    for key, forms in {**PLURALS, **NEW_PLURALS}.items():
        locs = {}
        for l in LANGS:
            one, other = forms[l]
            variations = {"other": unit(other)}
            if one:
                variations["one"] = unit(one)
            locs[l] = {"variations": {"plural": variations}}
        strings[key] = {"localizations": locs}
    for language, translations in extra.items():
        add_translated(strings, language, translations["Localizable"])
    # The web catalogue's {n}-style placeholders never reach here; guard anyway.
    for key, entry in strings.items():
        for l, loc in entry["localizations"].items():
            forms = loc.get("variations", {}).get("plural", {}).values() or [loc]
            for form in forms:
                v = form["stringUnit"]["value"]
                assert "{" not in v, (key, l, v)
    catalog = {"sourceLanguage": "en", "strings": dict(sorted(strings.items())), "version": "1.0"}
    info = {
        "sourceLanguage": "en",
        "strings": {k: {"localizations": {l: unit(v) for l, v in zip(LANGS, vals)}} for k, vals in INFOPLIST.items()},
        "version": "1.0",
    }
    for language, translations in extra.items():
        add_translated(info["strings"], language, translations["InfoPlist"])
    (RES / "Localizable.xcstrings").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (RES / "InfoPlist.xcstrings").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(strings)} strings × {len(LANGS) + len(PLURAL_CATEGORIES)} languages")


if __name__ == "__main__":
    main()
