/**
 * Módulo Câmeras (/cameras/ do portal, só SUPERADMIN): lojas e câmeras, alertas (um a um e em lote),
 * nova análise da IA, áreas das câmeras, indicadores (e CSV), aprendizado, configuração, ajustes da
 * loja, token e instalador. Vídeo ao vivo (WebRTC) abre a página da loja do portal dentro do app.
 * O portal nunca chama a loja: o que muda o agente vale no próximo sinal dele.
 */
import { api } from '../api';

export type Situacao = 'online' | 'offline' | 'sem_agente' | 'sem_equipamento';
export type Opcao = { valor: string; rotulo: string };
export type Problema = { nivel: 'erro' | 'atencao'; texto: string };

export type AlertaResumo = {
  id: number;
  loja: { id: number; nome: string };
  canal: string | null;
  tipo: 'ITEM_SUMIU' | 'FORA_HORARIO' | 'PERMANENCIA';
  tipo_rotulo: string;
  status: 'NOVO' | 'ANALISE' | 'CONFIRMADO' | 'FALSO';
  status_rotulo: string;
  confianca: number;
  prioridade: number;
  chance_real: number | null;
  repeticoes: number;
  motivo: string | null;
  criado_em: string;
  ultimo_em: string;
  video_status: 'SEM_VIDEO' | 'AGUARDANDO' | 'RECEBIDO' | 'APAGADO';
  video_rotulo: string;
  ia_status: 'PENDENTE' | 'FEITA' | 'ERRO' | null;
  ia_risco: number | null;
  ia_classificacao: string | null;
  /** Link assinado (5 min). */
  foto: string | null;
};

export type LojaResumo = {
  id: number;
  loja: string;
  coordenador: string | null;
  situacao: Situacao;
  situacao_rotulo: string;
  online: boolean;
  tem_equipamento: boolean;
  ultimo_contato: string | null;
  versao_agente: string | null;
  erro_agente: string | null;
  cameras: number;
  alertas_novos: number;
  problemas: Problema[];
  /** Última imagem da câmera principal (cache de 5 min do portal), por link assinado. */
  foto: string | null;
  foto_em: string | null;
};

export type InicioCameras = {
  ativo: boolean;
  total_lojas: number;
  online: number;
  sem_agente: number;
  total_cameras: number;
  novos: number;
  com_problema: number;
  lojas: LojaResumo[];
  recentes: AlertaResumo[];
  caminho_web: string;
};

export type CameraLoja = {
  id: number;
  numero: number;
  titulo: string;
  analisando: boolean;
  areas: number;
  imagem_ok: boolean | null;
  quadros_por_segundo: number | null;
  erro: string | null;
  foto: string | null;
  foto_em: string | null;
};

export type LojaDetalhe = LojaResumo & {
  abre_as: string;
  fecha_as: string;
  saude_em: string | null;
  saude: { rotulo: string; valor: string }[];
  cameras_lista: CameraLoja[];
  alertas: AlertaResumo[];
  ao_vivo: { disponivel: boolean; motivo: string | null };
  caminho_web: string;
};

export type FiltroAlertas = { status: string; loja?: string; tipo?: string };

export type PaginaAlertas = {
  filtros: { status: string; loja: string; tipo: string; de: string; ate: string };
  pagina: number;
  tem_mais: boolean;
  total: number;
  total_abertos: number;
  por_tipo: { valor: string; rotulo: string; abertos: number }[];
  opcoes: { status: Opcao[]; tipos: Opcao[]; motivos_falso: Opcao[]; lojas: Opcao[] };
  alertas: AlertaResumo[];
};

export type Momento = { segundo: number; o_que: string };

export type AlertaDetalhe = AlertaResumo & {
  observacao: string | null;
  motivo_falso: string | null;
  motivo_falso_rotulo: string | null;
  tratado_por: { id: number; nome: string } | null;
  tratado_em: string | null;
  /** Link assinado próprio (15 min, responde por pedaços para o player). */
  video: string | null;
  video_segundos: number;
  video_evento_segundo: number;
  video_tamanho: number;
  quadros: { indice: number; segundo: number; no_video: number; imagem: string }[];
  medidas: { rotulo: string; valor: string }[];
  historico: { chance: number | null; decisoes_canal: number; decisoes_loja: number };
  motivos_camera: { rotulo: string; quantos: number }[];
  rigor: string;
  ia: {
    status: string | null;
    status_rotulo: string | null;
    risco: number | null;
    classificacao: string | null;
    resumo: string | null;
    linha_do_tempo: Momento[];
    sinais_de_risco: string[];
    sinais_normais: string[];
    conferir_no_video: Momento[];
    recomendacao: string | null;
    modelo: string | null;
    em: string | null;
    erro: string | null;
  };
  equipe: { nome: string; horarios: string[]; como: string }[];
  na_tolerancia: boolean;
  caminho_web: string;
  opcoes: { status: Opcao[]; motivos_falso: Opcao[] };
  mensagem?: string;
};

export type Tratamento = { status: string; motivo_falso?: string; observacao?: string };

export type LinhaIndicador = {
  loja: { id: number; nome: string };
  cobertura: number;
  cobertura_porta: number;
  cobertura_mesa: number;
  tem_ponto: boolean;
  entradas: number | null;
  entradas_aviso: string | null;
  entradas_equipe: number | null;
  clientes: number | null;
  parcial_entradas: boolean;
  pico: string | null;
  atendimentos: number | null;
  mesas_aviso: string | null;
  parcial_mesas: boolean;
  longos: number;
  media: string;
  mediana: string;
  maior: string;
  por_mesa: { nome: string; quantos: number; media: string; mediana: string; maior: string }[];
  matinal_aviso: string | null;
  matinal_dias: number;
  matinal_medidos: number;
  matinal_sem_equipe: number;
  matinais: { data: string; inicio: string | null; duracao: string; pessoas: number }[];
  por_dia: {
    data: string;
    cobertura: number;
    entradas: number | null;
    clientes: number | null;
    atendimentos: number | null;
    mediana: string;
    matinal: 'sim' | 'nao' | 'sem_medicao' | 'sem_equipe' | null;
    equipe: number | null;
    primeira: string | null;
  }[];
};

export type Indicadores = {
  de: string;
  ate: string;
  hoje: string;
  um_dia: boolean;
  loja: number | null;
  lojas: Opcao[];
  total_entradas: number | null;
  total_clientes: number | null;
  lojas_com_medicao: number;
  total_lojas: number;
  cobertura_media: number;
  matinal_dias: number;
  matinal_medidos: number;
  matinal_com: number;
  matinal_medidas: number;
  total_atendimentos: number | null;
  total_longos: number;
  media_geral: string;
  mediana_geral: string;
  atendimento_maximo_min: number;
  por_hora: { hora: number; entradas: number; atendimentos: number; pe: number; pa: number }[];
  anterior: { de: string; ate: string; entradas: number | null; atendimentos: number | null } | null;
  linhas: LinhaIndicador[];
  caminho_web: string;
};

export type FiltroIndicadores = { de: string; ate: string; loja?: number | null };

export type TipoZona = 'MOSTRUARIO' | 'PORTA' | 'MESA' | 'TELA';
export type Sentido = 'direita' | 'esquerda' | 'cima' | 'baixo';
export type Zona = { nome: string; tipo: TipoZona; x: number; y: number; w: number; h: number; sentido?: Sentido };

export type CanalDetalhe = {
  id: number;
  numero: number;
  nome: string;
  titulo: string;
  ativo: boolean;
  ia_ativa: boolean;
  zonas: Zona[];
  loja: { id: number; nome: string };
  foto: string | null;
  tipos_zona: { valor: TipoZona; rotulo: string }[];
  sentidos: Sentido[];
  maximo_zonas: number;
  caminho_web: string;
  mensagem?: string;
};

export type Resultado = { ok: boolean; mensagem: string; avisos?: string[] };

export type AcaoLote = 'apagar' | 'FALSO' | 'ANALISE';
export type PedidoLote =
  | { acao: AcaoLote; ids: number[]; motivo_falso?: string }
  | { acao: AcaoLote; todos_do_filtro: '1'; filtros: { status: string; loja?: string; tipo?: string }; motivo_falso?: string };

export type Aprendizado = {
  confirmados: number;
  falsos: number;
  decididos: number;
  acertos_ia: number;
  total_ia: number;
  acerto_ia: number | null;
  motivos: { rotulo: string; quantos: number }[];
  linhas: {
    loja: string;
    loja_id: number;
    canal: string;
    tipo: string;
    confirmados: number;
    falsos: number;
    chance: number | null;
    /** -1 mais sensível · 0 normal · 1 mais exigente · 2 muito exigente (cameras/aprendizado.py ROTULO_RIGOR). */
    rigor: number;
    rigor_rotulo: string;
    motivos: { rotulo: string; quantos: number }[];
  }[];
  caminho_web: string;
};

export type GravadorLinha = {
  id: number;
  loja: string;
  coordenador: string | null;
  setor: string | null;
  tem_equipamento: boolean;
  situacao: Situacao;
  online: boolean;
  ultimo_contato: string | null;
  versao_agente: string | null;
  desatualizado: boolean;
  erro_agente: string | null;
  cameras: number;
  serial: string | null;
  serial_detectado: string | null;
  ip_local: string | null;
  problemas: Problema[];
};

export type Configuracao = {
  ativo: boolean;
  alterado_por: string | null;
  alterado_em: string | null;
  atualizar_agentes: boolean;
  avisos: { whatsapp: boolean; prioridade: number; destino: string; offline: boolean; offline_minutos: number };
  instalador: { publicado: boolean; versao: string | null; em: string | null; tamanho: number };
  gravadores: GravadorLinha[];
  acessos: { quem: string | null; acao: string; loja: string | null; detalhe: string | null; em: string }[];
  endereco: string;
  caminho_web: string;
};

export type PedidoConfiguracao =
  | { bloco: 'modulo'; ativo: boolean }
  | { bloco: 'atualizacao'; atualizar_agentes: boolean }
  | { bloco: 'avisos'; aviso_whatsapp: boolean; aviso_destino: string; aviso_prioridade: string; aviso_offline: boolean; aviso_offline_minutos: string };

export type Gravador = {
  id: number;
  loja: string;
  coordenador: string;
  serial: string;
  usuario: string;
  ip_local: string;
  porta_rtsp: number;
  caminho_rtsp: string;
  tem_equipamento: boolean;
  setor: { id: number; nome: string } | null;
  abre_as: string | null;
  fecha_as: string | null;
  matinal_inicio: string | null;
  matinal_fim: string | null;
  matinal_minutos: number;
  tolerancia_horario: number;
  alerta_fora_horario: boolean;
  alerta_permanencia: boolean;
  tem_senha: boolean;
  canais: number;
  tem_token: boolean;
  situacao: Situacao;
  versao_agente: string | null;
  erro_agente: string | null;
  serial_detectado: string | null;
  modelo_detectado: string | null;
  descoberta_em: string | null;
  ao_vivo_situacao: string | null;
  log_agente: string | null;
  log_agente_em: string | null;
  setores: { id: number; nome: string }[];
  instalador_publicado: boolean;
  caminho_web: string;
  /** Conexão direta Intelbras: o gravador manda evento + foto sem agente (Upload HTTP). */
  conexao_direta: ConexaoDireta;
  /** Conexão automática pela API Intelbras: o agente da loja (3.2+) lê o gravador e configura o Upload HTTP. */
  conexao_api?: ConexaoApi;
};

export type ConexaoApi = {
  versao_ok: boolean;
  versao_minima: string;
  esperando: boolean;
  pedido_em: string | null;
  lido_em: string | null;
  /** Sem o IP do gravador na loja não dá para pedir. */
  pode_pedir: boolean;
  resultado: {
    erro: string | null;
    modelo: string | null;
    firmware: string | null;
    serial: string | null;
    canais: { numero: number; nome: string }[];
    /** OK | SEM_SUPORTE | DISPONIVEL | … */
    upload_estado: string | null;
    upload_mensagem: string | null;
  } | null;
};

export type ConexaoDireta = {
  ligada: boolean;
  chave: string | null;
  servidor: string;
  caminho: string | null;
  url: string | null;
  /** configManager.cgi: aberto num navegador DENTRO da rede da loja, configura o gravador. */
  link_configuracao: string | null;
  eventos: string[];
  ultimo_envio_em: string | null;
  ultimo_evento: string | null;
  envios: number;
  recente: boolean;
};

/** Campos que o app manda ao salvar a loja: o que não vier fica como está. */
export type EdicaoGravador = Partial<{
  loja: string;
  coordenador: string;
  serial: string;
  usuario: string;
  senha: string;
  ip_local: string;
  porta_rtsp: string;
  caminho_rtsp: string;
  tem_equipamento: boolean;
  setor: number | '';
  abre_as: string;
  fecha_as: string;
  matinal_inicio: string;
  matinal_fim: string;
  matinal_minutos: string;
  tolerancia_horario: string;
  alerta_fora_horario: boolean;
  alerta_permanencia: boolean;
  canais: string;
}>;

export type ArquivoPlanilha = { uri: string; nome: string; tipo: string };

export const cameras = {
  async inicio() {
    const { data } = await api.get<InicioCameras>('/m/cameras/');
    return data;
  },
  async loja(id: number) {
    const { data } = await api.get<LojaDetalhe>(`/m/cameras/lojas/${id}/`);
    return data;
  },
  async alertas(f: FiltroAlertas, pagina: number) {
    const { data } = await api.get<PaginaAlertas>('/m/cameras/alertas/', { params: { ...f, pagina } });
    return data;
  },
  async alerta(id: number) {
    const { data } = await api.get<AlertaDetalhe>(`/m/cameras/alertas/${id}/`);
    return data;
  },
  async tratar(id: number, corpo: Tratamento) {
    const { data } = await api.post<AlertaDetalhe>(`/m/cameras/alertas/${id}/tratar/`, corpo);
    return data;
  },
  async indicadores(f: FiltroIndicadores) {
    const { data } = await api.get<Indicadores>('/m/cameras/indicadores/', { params: { de: f.de, ate: f.ate, loja: f.loja ?? '' } });
    return data;
  },
  async lote(pedido: PedidoLote) {
    const { data } = await api.post<Resultado>('/m/cameras/alertas/lote/', pedido);
    return data;
  },
  async reanalisar(id: number) {
    const { data } = await api.post<Resultado & { ia_status: string | null }>(`/m/cameras/alertas/${id}/ia/`, {});
    return data;
  },
  async canal(id: number) {
    const { data } = await api.get<CanalDetalhe>(`/m/cameras/canais/${id}/`);
    return data;
  },
  async salvarCanal(id: number, corpo: { nome?: string; ia_ativa?: boolean; zonas?: Zona[] }) {
    const { data } = await api.post<CanalDetalhe>(`/m/cameras/canais/${id}/`, corpo);
    return data;
  },
  async aprendizado() {
    const { data } = await api.get<Aprendizado>('/m/cameras/aprendizado/');
    return data;
  },
  async configuracao() {
    const { data } = await api.get<Configuracao>('/m/cameras/configuracao/');
    return data;
  },
  async salvarConfiguracao(pedido: PedidoConfiguracao) {
    const { data } = await api.post<Resultado & { configuracao: Configuracao }>('/m/cameras/configuracao/', pedido);
    return data;
  },
  async importar(arquivo: ArquivoPlanilha) {
    const corpo = new FormData();
    // React Native aceita {uri, name, type} no FormData.
    corpo.append('planilha', { uri: arquivo.uri, name: arquivo.nome, type: arquivo.tipo } as unknown as Blob);
    const { data } = await api.post<Resultado>('/m/cameras/configuracao/importar/', corpo, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
    return data;
  },
  async gravador(id: number) {
    const { data } = await api.get<Gravador>(`/m/cameras/gravadores/${id}/`);
    return data;
  },
  async salvarGravador(id: number, corpo: EdicaoGravador) {
    const { data } = await api.post<Resultado & { gravador: Gravador }>(`/m/cameras/gravadores/${id}/`, corpo);
    return data;
  },
  async token(id: number) {
    const { data } = await api.post<{ ok: boolean; loja: string; token: string; mensagem: string }>(`/m/cameras/gravadores/${id}/token/`, {});
    return data;
  },
  async conexaoDireta(id: number, acao: 'ligar' | 'trocar' | 'desligar') {
    const { data } = await api.post<Resultado & { gravador: Gravador }>(`/m/cameras/gravadores/${id}/conexao-direta/`, { acao });
    return data;
  },
  async conectarApi(id: number) {
    const { data } = await api.post<Resultado & { gravador: Gravador }>(`/m/cameras/gravadores/${id}/conectar-api/`, {});
    return data;
  },
  async instalador(id: number) {
    const { data } = await api.post<{ ok: boolean; link: string; loja: string; validade_min: number; mensagem: string }>(`/m/cameras/gravadores/${id}/instalador/`, {});
    return data;
  },
  async csvIndicadores(f: FiltroIndicadores) {
    const { data } = await api.get<{ link: string; nome: string }>('/m/cameras/indicadores/csv/', { params: { de: f.de, ate: f.ate, loja: f.loja ?? '' } });
    return data;
  },
};
