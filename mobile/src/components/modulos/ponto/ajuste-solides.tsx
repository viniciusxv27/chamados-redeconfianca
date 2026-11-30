/**
 * Ajuste de ponto na Sólides: o mesmo formulário do modal da web (templates/tangerino/_modal_ajuste.html).
 * "Meu ponto" pede (vai para o setor responsável); o setor responsável edita direto (grava na hora).
 * Alterar = escolhe a batida e o horário certo; Incluir = horário + justificativa da Sólides;
 * Remover par = escolhe a ENTRADA do par.
 */
import { type ReactNode, useState } from 'react';
import { Alert, View } from 'react-native';

import { Botao, Campo, Chip, Selo, Texto } from '@/components/ui';
import { estado, fontes } from '@/constants/theme';
import { usePedirAjuste } from '@/hooks/modulos/ponto';
import { mensagemDoErro } from '@/services/api';
import type { Batida, Justificativa, Opcao, PedidoAjuste, TipoAjusteSolides } from '@/services/modulos/ponto';
import { tempoRelativo } from '@/utils/formatar';

import { CampoData, CampoHora, dataDoIso, EscolhaEmChips, isoDaData } from './campos';
import { Folha } from './folha';
import { AZUL_PONTO, diaPorExtenso, Faixa } from './pecas';

export const COR_PEDIDO: Record<PedidoAjuste['status'], string> = {
  PENDENTE: estado.info,
  APLICADA: estado.sucesso,
  RECUSADA: estado.perigo,
  ERRO: estado.alerta,
  CANCELADA: '#6B7280',
};

const TIPOS_PADRAO: Opcao[] = [
  { valor: 'ALTERAR', rotulo: 'Alterar horário' },
  { valor: 'INCLUIR', rotulo: 'Incluir batida' },
  { valor: 'EXCLUIR', rotulo: 'Remover par' },
];

export function FolhaAjusteSolides({
  aberta,
  dia,
  eventos,
  justificativas,
  tipos,
  direto,
  usuarioId,
  nome,
  aoFechar,
  aoConcluir,
}: {
  aberta: boolean;
  dia: string;
  eventos: Batida[];
  justificativas: Justificativa[];
  tipos?: Opcao[];
  /** Setor responsável editando o ponto de alguém: grava direto na Sólides. */
  direto?: boolean;
  usuarioId?: number;
  nome?: string;
  aoFechar: () => void;
  aoConcluir?: (mensagem: string) => void;
}) {
  const pedir = usePedirAjuste();
  const [tipo, setTipo] = useState<TipoAjusteSolides>('ALTERAR');
  const [antigo, setAntigo] = useState<string>('');
  const [data, setData] = useState(dataDoIso(dia));
  const [hora, setHora] = useState('');
  const [just, setJust] = useState('');
  const [motivo, setMotivo] = useState('');
  const [erro, setErro] = useState<string | null>(null);

  const opcoesTipo = (tipos?.length ? tipos : TIPOS_PADRAO).map((o) =>
    o.valor === 'EXCLUIR' ? { ...o, rotulo: 'Remover par' } : o,
  );
  const escolhiveis = tipo === 'EXCLUIR' ? eventos.filter((e) => e.tipo === 'ENTRADA') : eventos;

  function limpar() {
    setTipo('ALTERAR');
    setAntigo('');
    setHora('');
    setJust('');
    setMotivo('');
    setErro(null);
  }

  function fechar() {
    limpar();
    aoFechar();
  }

  function enviar() {
    setErro(null);
    const isoDia = isoDaData(data);
    if (tipo !== 'EXCLUIR' && (!isoDia || !/^\d{2}:\d{2}$/.test(hora))) {
      setErro('Informe o dia e o horário certo (HH:MM).');
      return;
    }
    if (tipo !== 'INCLUIR' && !antigo) {
      setErro('Escolha a batida que vai mudar.');
      return;
    }
    if (tipo === 'INCLUIR' && !just) {
      setErro('Escolha a justificativa (a Sólides exige para incluir batida).');
      return;
    }
    if (motivo.trim().length < 5) {
      setErro('Conte o motivo do ajuste.');
      return;
    }
    const escolhida = justificativas.find((j) => String(j.id) === just);
    const campos = {
      tipo,
      dia,
      motivo: motivo.trim(),
      antigo: tipo === 'INCLUIR' ? undefined : antigo,
      novo: tipo === 'EXCLUIR' ? undefined : `${isoDia}T${hora}`,
      justificativa_id: tipo === 'INCLUIR' && escolhida ? escolhida.id : undefined,
      justificativa_texto: tipo === 'INCLUIR' && escolhida ? escolhida.nome : undefined,
      ...(direto ? { direto: '1' as const, usuario_id: usuarioId } : {}),
    };
    const resumo =
      tipo === 'EXCLUIR'
        ? 'Remover o par entrada/saída na Sólides?'
        : tipo === 'INCLUIR'
          ? `Incluir a batida de ${data} às ${hora}?`
          : `Trocar a batida para ${hora}?`;
    Alert.alert(
      direto ? 'Gravar direto na Sólides?' : 'Enviar o pedido?',
      direto ? `${resumo}\n\nO ajuste vai para a Sólides agora${nome ? ` (ponto de ${nome})` : ''}.` : `${resumo}\n\nO pedido vai para o setor responsável aprovar.`,
      [
        { text: 'Voltar', style: 'cancel' },
        {
          text: direto ? 'Gravar' : 'Enviar',
          style: tipo === 'EXCLUIR' ? 'destructive' : 'default',
          onPress: () =>
            pedir.mutate(campos, {
              onSuccess: (r) => {
                if (!r.ok) {
                  setErro(r.erro ?? 'A Sólides recusou o ajuste.');
                  return;
                }
                const msg = r.mensagem ?? 'Pedido enviado.';
                limpar();
                aoFechar();
                aoConcluir?.(msg);
              },
              onError: (e) => setErro(mensagemDoErro(e)),
            }),
        },
      ],
    );
  }

  return (
    <Folha aberta={aberta} titulo={direto ? `Editar ponto${nome ? ` · ${nome}` : ''}` : 'Ajustar ponto'} aoFechar={fechar}>
      <Texto variante="legenda" tom="suave" style={{ textTransform: 'capitalize' }}>
        {diaPorExtenso(dia)}
      </Texto>
      <EscolhaEmChips rotulo="O que ajustar" opcoes={opcoesTipo} valor={tipo} aoEscolher={(v) => { setTipo(v as TipoAjusteSolides); setAntigo(''); }} />
      {tipo !== 'INCLUIR' ? (
        <View className="gap-2">
          <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito }}>
            {tipo === 'EXCLUIR' ? 'Entrada do par que sai' : 'Batida'}
          </Texto>
          {escolhiveis.length ? (
            <View className="flex-row flex-wrap gap-2">
              {escolhiveis.map((e) => (
                <Chip key={e.iso} rotulo={`${e.hora} · ${e.tipo === 'ENTRADA' ? 'entrada' : 'saída'}`} ativo={antigo === e.iso} onPress={() => setAntigo(e.iso)} />
              ))}
            </View>
          ) : (
            <Texto variante="legenda" tom="fraco">
              Nenhuma batida neste dia.
            </Texto>
          )}
          {tipo === 'EXCLUIR' ? (
            <Texto variante="legenda" tom="fraco">
              Remove a entrada e a saída daquele par na Sólides.
            </Texto>
          ) : null}
        </View>
      ) : null}
      {tipo !== 'EXCLUIR' ? (
        <View className="flex-row gap-3">
          <View style={{ flex: 1.4 }}>
            <CampoData rotulo="Dia do horário certo" valor={data} aoMudar={setData} atalhos={false} />
          </View>
          <View className="flex-1">
            <CampoHora rotulo="Horário certo" valor={hora} aoMudar={setHora} />
          </View>
        </View>
      ) : null}
      {tipo === 'INCLUIR' ? (
        justificativas.length ? (
          <EscolhaEmChips rotulo="Justificativa (Sólides)" opcoes={justificativas.map((j) => ({ valor: String(j.id), rotulo: j.nome }))} valor={just} aoEscolher={setJust} />
        ) : (
          <Faixa icone="alert-circle-outline" texto="A Sólides não devolveu as justificativas agora: incluir batida fica indisponível." cor={estado.alerta} />
        )
      ) : null}
      <Campo rotulo="Motivo" placeholder="Ex.: esqueci de bater a volta do almoço" value={motivo} onChangeText={setMotivo} multiline maxLength={1000} />
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo={direto ? 'Gravar na Sólides' : 'Enviar pedido'} icone={direto ? 'save-outline' : 'send-outline'} carregando={pedir.isPending} onPress={enviar} />
    </Folha>
  );
}

/** Um pedido de ajuste (lista do colaborador ou do setor responsável). */
export function LinhaPedido({ pedido, mostrarPessoa, acoes }: { pedido: PedidoAjuste; mostrarPessoa?: boolean; acoes?: ReactNode }) {
  return (
    <View className="gap-1.5">
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
          {mostrarPessoa && pedido.pessoa ? `${pedido.pessoa.nome} · ` : ''}
          {pedido.tipo_nome} · {pedido.resumo}
        </Texto>
        <Selo texto={pedido.status_nome} cor={COR_PEDIDO[pedido.status] ?? AZUL_PONTO} />
      </View>
      <Texto variante="legenda" tom="fraco">
        {diaPorExtenso(pedido.dia)} · {pedido.direto ? 'editado direto' : 'pedido'} {tempoRelativo(pedido.criado_em)}
        {mostrarPessoa && pedido.solicitante && pedido.pessoa && pedido.solicitante.id !== pedido.pessoa.id ? ` por ${pedido.solicitante.nome}` : ''}
      </Texto>
      <Texto variante="legenda" tom="suave">
        Motivo: {pedido.motivo}
      </Texto>
      {pedido.justificativa ? (
        <Texto variante="legenda" tom="fraco">
          Justificativa: {pedido.justificativa}
        </Texto>
      ) : null}
      {pedido.resposta ? (
        <Texto variante="legenda" tom="suave">
          Resposta: {pedido.resposta}
        </Texto>
      ) : null}
      {pedido.retorno_solides ? (
        <Texto variante="legenda" style={{ color: estado.alerta }}>
          A Sólides recusou: {pedido.retorno_solides}
        </Texto>
      ) : null}
      {mostrarPessoa && pedido.decidido_por ? (
        <Texto variante="legenda" tom="fraco">
          Decidido por {pedido.decidido_por.nome}
        </Texto>
      ) : null}
      {acoes}
    </View>
  );
}

