# Jarvis

Assistente pessoal local para projetos, pesquisa e agenda. O Jarvis v1 é executado no próprio Windows e disponibiliza uma interface web servida pelo FastAPI.

## Requisitos

- Python 3.11 ou superior
- Windows, Linux ou macOS para desenvolvimento

## Configuração do ambiente

PowerShell, na raiz do repositório:

    py -3 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements-dev.txt

Copie `.env.example` para `.env` e preencha as chaves de serviços externos. Na primeira execução, o Jarvis pede uma senha e os caminhos absolutos das pastas de projetos e Obsidian. Esses caminhos ficam em `config.json` no diretório local de dados; o hash da senha fica em `auth.json`. A chave da sessão é gerada novamente a cada inicialização.

Linux/macOS:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install --upgrade pip
    pip install -r requirements-dev.txt

## Executar em desenvolvimento

Com o ambiente virtual ativado:

    uvicorn jarvis.main:app --reload --host 127.0.0.1 --port 8000

Acesse http://127.0.0.1:8000. O endpoint de saúde fica em http://127.0.0.1:8000/health.

## Testes

    pytest

Os testes usam a interface HTTP da aplicação e não dependem de serviços externos.

## Estrutura inicial

    jarvis/main.py
    jarvis/routers/projects.py
    jarvis/routers/research.py
    jarvis/routers/calendar.py
    templates/index.html
    static/css/styles.css
    static/js/app.js
    tests/

As integrações de projetos, pesquisa, agenda e conversa serão implementadas nos tickets seguintes.
