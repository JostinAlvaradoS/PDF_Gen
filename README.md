# DocEditor

Convierte PDF/DOCX en un editor interactivo y exporta a un `.zip` con `index.html` funcional.

## Estructura

```
doceditor/
├── backend/
│   ├── main.py          ← FastAPI server
│   ├── extractor.py     ← Lógica de extracción PDF/DOCX
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── App.jsx      ← Editor React completo
    │   └── main.jsx
    ├── index.html
    ├── package.json
    └── vite.config.js
```

## Setup

### Backend (Python)

```bash
cd backend
pip install -r requirements.txt
python main.py
# → corre en http://localhost:8000
```

### Frontend (React)

```bash
cd frontend
npm install
npm run dev
# → abre http://localhost:3000
```

## Flujo de uso

1. Abre `http://localhost:3000`
2. Arrastra tu PDF o DOCX al área de carga
3. El documento aparece como bloques editables
4. Edita, reordena (drag & drop), agrega secciones con IA
5. Haz clic en **Exportar ZIP** → descarga `nombre.zip`
6. Descomprime y abre `index.html` en cualquier navegador

## Tipos de bloque

| Tipo       | Descripción                    |
|------------|-------------------------------|
| h1/h2/h3   | Títulos y subtítulos           |
| text       | Párrafos                       |
| bullet     | Listas                         |
| table      | Tablas editables               |
| image      | Imágenes subidas               |
| button     | Botón con link                 |
| annotation | Nota/comentario destacado      |
| divider    | Separador horizontal           |

## API Endpoints

- `POST /extract` — recibe PDF/DOCX, devuelve JSON de bloques
- `POST /export-zip` — recibe bloques JSON, devuelve .zip
# PDF_Gen
