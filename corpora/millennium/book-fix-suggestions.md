# Millennium book text repairs

Story-text repairs applied to the EPUB files in `corpora/millennium/books`.

Book 3 was not changed. The restored Book 2 wording matches the Knopf/Keeland text. Folder names and ICQ lines are stored as escaped text, `&lt;...&gt;`, so the names and chat lines stay in the book.

| # | Book | Place | Before | After |
|---|---|---|---|---|
| 1 | Book 2 | `The_Girl_who-ayed_with_Fire_split_048.html`, last narrative paragraph of Chapter 20 | `He wished he had Berger to keep him co` | `He wished he had Berger to keep him company.` |
| 2 | Book 2 | `The_Girl_who-ayed_with_Fire_split_006.html`, Chapter 1 formulas | `6 = 2^1 x (2^2 − l)`<br>`28 = 2^2 x (2^3 − l)`<br>`496 = 2^4 x (2^5 − l)`<br>`8,128 = 2^6 x (2^7 − l)` | `6 = 2^1 x (2^2 − 1)`<br>`28 = 2^2 x (2^3 − 1)`<br>`496 = 2^4 x (2^5 − 1)`<br>`8,128 = 2^6 x (2^7 − 1)` |
| 3 | Book 1 | `The_Girl_with_the_Dragon_Tattoo_split_019.html`, Chapter 11 | Leftover paragraph `“I don’t want to discuss the matter.” Blomkvist` immediately before the full paragraph | Leftover paragraph removed. The full paragraph remains: `“I don’t want to discuss the matter.” Blomkvist cut the discussion short. ...` |
| 4 | Book 2 | `The_Girl_who-ayed_with_Fire_split_046.html` | `tic-tac-<a></a>toe` | `tic-tac-toe` |
| 5 | Book 2 | `The_Girl_who-ayed_with_Fire_split_024.html` | `a folder named , apparently a book project` | `a folder named <Dag Svensson>, apparently a book project` |
| 6 | Book 2 | `The_Girl_who-ayed_with_Fire_split_026.html` | `She found a folder with the short but sweet name .` | `She found a folder with the short but sweet name <Zala>.` |
| 7 | Book 2 | `The_Girl_who-ayed_with_Fire_split_026.html` | `The folder named was disappointingly brief` | `The folder named <Zala> was disappointingly brief` |
| 8 | Book 2 | `The_Girl_who-ayed_with_Fire_split_026.html` | `both were in a folder named there must be a connection` | `both were in a folder named <Zala> there must be a connection` |
| 9 | Book 2 | `The_Girl_who-ayed_with_Fire_split_034.html` | `a folder labelled .` | `a folder labelled <Sources_confidential>.` |
| 10 | Book 2 | `The_Girl_who-ayed_with_Fire_split_042.html` | `a folder that he named and put an icon for it` | `a folder that he named <Lisbeth Salander> and put an icon for it` |
| 11 | Book 2 | `The_Girl_who-ayed_with_Fire_split_044.html` | `He opened the folder and discovered a new document.` | `He opened the folder <Lisbeth Salander> and discovered a new document.` |
| 12 | Book 2 | `The_Girl_who-ayed_with_Fire_split_046.html` | `he discovered the folder on Svensson’s computer` | `he discovered the folder <Zala> on Svensson’s computer` |
| 13 | Book 2 | `The_Girl_who-ayed_with_Fire_split_046.html` | `in the folder.` | `in the <Zala> folder.` |
| 14 | Book 2 | `The_Girl_who-ayed_with_Fire_split_046.html` | `he opened the folder.` | `he opened the <Lisbeth Salander> folder.` |
| 15 | Book 2 | `The_Girl_who-ayed_with_Fire_split_048.html` | `the same folder.` | `the same <Zala> folder.` |
| 16 | Book 2 | `The_Girl_who-ayed_with_Fire_split_048.html` | `contents of the folder named .` | `contents of the folder named <Zala>.` |
| 17 | Book 2 | `The_Girl_who-ayed_with_Fire_split_048.html` | `in the folder.` | `in the <Zala> folder.` |
| 18 | Book 2 | `The_Girl_who-ayed_with_Fire_split_052.html` | `She found the folder and the document [To Sally]` | `She found the folder <Lisbeth Salander> and the document [To Sally]` |
| 19 | Book 2 | `The_Girl_who-ayed_with_Fire_split_056.html` | `created a new document in the folder which she called [Ring corner]` | `created a new document in the folder <Lisbeth Salander> which she called [Ring corner]` |
| 20 | Book 2 | `The_Girl_who-ayed_with_Fire_split_068.html` | `she opened the folder .` | `she opened the folder <Lisbeth Salander>.` |
| 21 | Book 2 | `The_Girl_who-ayed_with_Fire_split_068.html` | `opened the folder to look for her reply.` | `opened the folder <Lisbeth Salander> to look for her reply.` |
| 22 | Book 2 | `The_Girl_who-ayed_with_Fire_split_054.html`, after `She clicked on ICQ and typed the words:` | Chat lines missing | `<What do you want Plague?>`<br>`<Wasp. You’re hard to find. Don’t you ever check your mail?>`<br>`<How’d you find me?>`<br>`<Skiöld. I’ve got the same list. I assumed you’d be using one of the identities with the highest authorization.>`<br>`<What do you want?>`<br>`<Who is this Zalachenko you did the search on?>`<br>`<MYOB.>`<br>`<?>`<br>`<Mind Your Own Business.>`<br>`<What’s happening?>`<br>`<FO, Plague>`<br>`<I thought I had a social handicap, as you call it. If I believed the papers, I’d seem totally normal compared to you.>`<br>`< >`<br>`<Fuck you too. Need help?>` |
| 23 | Book 2 | `The_Girl_who-ayed_with_Fire_split_054.html`, after `Plague typed another line:` | Chat lines missing | `<Still there? Do you need help getting out of the country?>`<br>`<No.>`<br>`<Why did you shoot them?>`<br>`<Piss off.>`<br>`<Do you intend to shoot more people, and if so do I have to worry? I’m probably the only one who can track you.>`<br>`<Mind your own business and you don’t have to worry.>`<br>`<I’m not worried. Look for me on hotmail if you need anything. Weapon? New passport?>`<br>`<You’re a sociopath.>`<br>`<Compared to you you mean?>` |
| 24 | Book 2 | `The_Girl_who-ayed_with_Fire_split_054.html`, after `She pinged his ICQ:` | Chat lines missing | `<How’d you do that?>`<br>`<Four computers in his household. Can you imagine?—they have no firewall. Security zero. All I had to do was plug in the cable and upload. My expenses are 6,000 kronor. Can you handle it?>`<br>`<Yep. Plus a bonus for the quick work.>` |
| 25 | Book 2 | `The_Girl_who-ayed_with_Fire_split_020.html` | `passersby She felt sure` | `passersby. She felt sure` |
| 26 | Book 2 | `The_Girl_who-ayed_with_Fire_split_026.html` | `carefully During the next hour` | `carefully. During the next hour` |
| 27 | Book 2 | `The_Girl_who-ayed_with_Fire_split_040.html` | `she was guilty Finally he asked` | `she was guilty. Finally he asked` |
| 28 | Book 2 | `The_Girl_who-ayed_with_Fire_split_070.html` | `lingonberry But the funny thing was` | `lingonberry. But the funny thing was` |
| 29 | Book 1 | `The_Girl_with_the_Dragon_Tattoo_split_012.html` | `Plague_ xyz_666@hotmail.com` | `Plague_xyz_666@hotmail.com` |

## Audit

- Book 1 and Book 2 EPUBs open cleanly. `mimetype` is still the first stored entry.
- Only the files named above changed. Book 3 is byte-identical to the pre-repair copy.
- Extracted text contains the restored chapter ending, formulas, folder names, ICQ lines, periods, `tic-tac-toe`, and the unspaced email address.
- The leftover Book 1 fragment, the fake folder tags, and the damaged ICQ tags are gone.
- Book 1 still has Chapters 1–29. Book 2 still has Chapters 1–32.
