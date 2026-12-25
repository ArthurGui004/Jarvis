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

Copie `.env.example` para `.env` e informe `GEMINI_API_KEY` e, opcionalmente, `GEMINI_MODEL`. Na primeira execução, o Jarvis pede uma senha e os caminhos absolutos das pastas de projetos e Obsidian. Esses caminhos ficam em `config.json` no diretório local de dados; o hash da senha fica em `auth.json`. A chave da sessão é gerada novamente a cada inicialização. A pesquisa web usa DuckDuckGo e não exige chave adicional.

Linux/macOS:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install --upgrade pip
    pip install -r requirements-dev.txt

## Iniciar no Windows

Com as dependências instaladas no ambiente `.venv` do projeto, execute `iniciar-jarvis.bat` na raiz. A janela do terminal permanece aberta com o servidor; o navegador é aberto quando o endpoint local fica pronto. Fechar o navegador não encerra o servidor. Executar o launcher outra vez abre a interface existente, sem iniciar uma segunda cópia. Se a porta 8000 estiver ocupada por outro serviço, o launcher informa o conflito e não inicia outro processo.

Na interface, **Encerrar Jarvis** pede confirmação antes de desligar o servidor iniciado pelo launcher. Também é possível pressionar `Ctrl+C` no terminal. O launcher usa `.venv\Scripts\python.exe`; se o ambiente não existir, crie-o e instale as dependências:

    py -3 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

## Conectar o Google Agenda

Na tela **Configurar pastas**, informe o OAuth Client ID e o Client Secret de um cliente OAuth criado no Google Cloud. O Jarvis guarda essas credenciais em `google_calendar_client.json` no diretório local de dados e o arquivo é ignorado pelo Git. Configure no Google Cloud este URI de redirecionamento (`http://127.0.0.1:8000/api/calendar/oauth/callback`) e habilite a Google Calendar API. A permissão solicitada é somente leitura. Depois, use **Conectar Google Agenda** na interface.

## Executar em desenvolvimento

Com o ambiente virtual ativado:

    uvicorn jarvis.main:app --reload --host 127.0.0.1 --port 8000

Acesse http://127.0.0.1:8000. O endpoint de saúde fica em http://127.0.0.1:8000/health.

## Testes

    pytest

Os testes usam a interface HTTP da aplicação e não dependem de serviços externos.

Os testes automatizados cobrem os contratos dos serviços, autenticação, CSRF, confirmação de ações, pesquisa e agenda com provedores simulados, além do launcher. O workflow do GitHub Actions executa `pytest` e `compileall` em cada pull request para `main`. A integração real com Gemini, pesquisa externa, Google OAuth, editores, microfone e launcher deve ser conferida manualmente no Windows.

## Funcionalidades

- Conversa estruturada com Gemini; o modelo classifica intenções, mas o backend valida e escolhe as ferramentas.
- Pesquisa web com fontes, síntese dos trechos encontrados e salvamento automático em `99 - Jarvis/Pesquisas` no Obsidian. A síntese usa os excertos do mecanismo de busca; confira as fontes originais para contexto e atualização.
- Consulta somente leitura da agenda dos próximos sete dias, com destaque por regras fixas e palavras-chave personalizadas.
- Abrir projetos exige confirmação explícita. Pesquisa e leitura da agenda são ações livres e não pedem confirmação.
- Pedidos mistos que combinem uma ferramenta permitida com uma ação fora do escopo são interrompidos para perguntar se o Dono deseja executar somente a parte permitida; nada é executado nesse primeiro turno.
- O servidor escuta apenas em `127.0.0.1`; credenciais, tokens e dados locais ficam fora do Git.

## Estrutura do projeto

    jarvis/main.py
    jarvis/routers/projects.py
    jarvis/routers/research.py
    jarvis/routers/calendar.py
    templates/index.html
    static/css/styles.css
    static/js/app.js
    tests/

Para concluir a validação da versão no Windows, siga a checklist abaixo e registre qualquer falha antes de fechar a issue principal.


### Checklist manual no Windows

- [ ] Instalar dependências a partir de `requirements-dev.txt`.
- [ ] Iniciar com `iniciar-jarvis.bat`; verificar que a janela do terminal permanece aberta.
- [ ] Executar o `.bat` novamente e confirmar que a instância existente é reutilizada.
- [ ] Entrar, configurar as pastas e recarregar a tela para confirmar que as palavras-chave continuam preenchidas.
- [ ] Pesquisar pelo chat e confirmar fontes e arquivo Markdown no Obsidian.
- [ ] Conectar o Google Agenda e confirmar que eventos são lidos sem qualquer operação de escrita.
- [ ] Abrir um projeto único e confirmar que nada abre antes da aprovação.
- [ ] Criar nomes de projeto duplicados e selecionar o caminho correto no chat.
- [ ] Testar VS Code e Antigravity instalados, inclusive caminhos com espaços.
- [ ] Testar microfone, leitura em voz alta, cancelamento e confirmação por voz.
- [ ] Fechar o navegador e confirmar que o backend continua ativo; encerrar pela interface e testar `Ctrl+C`.
