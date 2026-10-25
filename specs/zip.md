# Unterschiedliche Arten von Zip Archiven:
1. Plain-Zip mit Bildern ohne Prompt und Unterverzeichnis

2. im Media_gallery_backup format:

   root: galleries\
   subdir: general

   => prompt als <filename>.info.json\
   => Bild asl <filename>.jpeg

3. im Tornado Archiv Format:

   root: Tornado_Img(1) entspricht dem Dateiname ohne Endung Tornado_Img(1).zip\  
		 Wenn Tornado_Img(1)(1).zip ist der Verzeichnisname immer noch Tornado_Img(1)\
   subdir: img\
        Enthält:

		subdir: .jpeg
			Bild Datei: 2026-07-09T14-06-47.jpeg
		subdir: .png
		subdir: .webp

    subdir: meta\ (in echten Archiven: mdata)
		Enthält:

		subdir: .json
		    prompt Datei: 2026-07-09T14-06-47.json
		subdir: .txt

4. Bild- und .json prompts als einfache Dateien  
