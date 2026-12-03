# Importação de arquivos BDMEP

1. Envie o CSV diário exportado do BDMEP para esta pasta.
2. Para a estação convencional de Indaial, use o caminho `data/importacoes/bdmep/83872.csv`.
3. Abra **Actions → Importar estação convencional do INMET (BDMEP)** e execute o workflow, mantendo o caminho padrão.

O importador valida o formato e as coordenadas, preserva campos ausentes, compacta a série e atualiza o catálogo histórico. A Action remove o CSV de entrada da árvore de trabalho ao publicar a base processada. Como qualquer arquivo já commitado, o upload original continua no histórico de commits do Git.
