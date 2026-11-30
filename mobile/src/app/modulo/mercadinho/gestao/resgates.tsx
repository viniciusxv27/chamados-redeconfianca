import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { CampoData, compartilharPlanilha, dataDoIso, Folha, isoDaData, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { COR_STATUS_RESGATE, cs, dataCurta, FotoPremio, Informacoes } from '@/components/modulos/mercadinho/pecas';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, BotaoIcone, Campo, Cartao, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAvisarRetirada, useMudarResgate, useResgatesGestao } from '@/hooks/modulos/mercadinho';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ResgateGestao, StatusResgate } from '@/services/modulos/mercadinho';
import { dataHora } from '@/utils/formatar';

const FILTROS: { valor: StatusResgate | undefined; rotulo: string }[] = [
  { valor: undefined, rotulo: 'Todos' },
  { valor: 'PENDENTE', rotulo: 'Pendentes' },
  { valor: 'APROVADO', rotulo: 'Aprovados' },
  { valor: 'ENTREGUE', rotulo: 'Entregues' },
  { valor: 'CANCELADO', rotulo: 'Cancelados' },
];

type Acao = { tipo: 'APROVADO' | 'ENTREGUE' | 'CANCELADO' | 'RETIRADA'; resgate: ResgateGestao };

const TITULO: Record<Acao['tipo'], string> = {
  APROVADO: 'Aprovar resgate',
  ENTREGUE: 'Marcar como entregue',
  CANCELADO: 'Cancelar resgate',
  RETIRADA: 'Avisar retirada na SEDE',
};

/** Resgates da rede (prizes/manage_redemptions.html): aprovar, avisar a retirada, entregar, cancelar e a planilha. */
export default function ResgatesGestao() {
  const params = useLocalSearchParams<{ premio?: string; nome?: string }>();
  const premio = Number(params.premio) || undefined;
  const [status, setStatus] = useState<StatusResgate | undefined>(premio ? undefined : 'PENDENTE');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const consulta = useResgatesGestao({ status, busca, premio });
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const primeira = consulta.data?.pages[0];
  const [acao, setAcao] = useState<Acao | null>(null);
  const [observacao, setObservacao] = useState('');
  const [prazo, setPrazo] = useState('');
  const mudar = useMudarResgate();
  const avisar = useAvisarRetirada();
  const [baixando, setBaixando] = useState(false);

  const abrir = (tipo: Acao['tipo'], resgate: ResgateGestao) => {
    setObservacao('');
    setPrazo(dataDoIso(resgate.retirar_ate));
    setAcao({ tipo, resgate });
  };

  const concluir = () => {
    if (!acao) return;
    const fim = { onSuccess: (r: { mensagem: string }) => (setAcao(null), Alert.alert('Pronto', r.mensagem)), onError: (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e)) };
    if (acao.tipo === 'RETIRADA') {
      const iso = isoDaData(prazo);
      if (!iso) return Alert.alert('Retirada', 'Informe a data limite (DD/MM/AAAA).');
      avisar.mutate({ id: acao.resgate.id, prazo: iso }, fim);
    } else {
      mudar.mutate({ id: acao.resgate.id, status: acao.tipo, observacao: observacao.trim() }, fim);
    }
  };

  async function baixar() {
    setBaixando(true);
    try {
      const { data } = await consulta.refetch(); // o link vale 5 min: pede um novo
      const url = data?.pages[0]?.planilha;
      if (url) await compartilharPlanilha(url, 'resgates.xlsx');
    } finally {
      setBaixando(false);
    }
  }

  const contagem = primeira?.contagem;
  return (
    <>
      <TelaLista
        titulo={premio ? 'Resgates do prêmio' : 'Resgates'}
        subtitulo={params.nome ?? 'Gestão do Mercadinho'}
        consulta={consulta}
        itens={itens}
        chave={(r) => String(r.id)}
        direita={<BotaoIcone icone={baixando ? 'hourglass-outline' : 'download-outline'} rotulo="Baixar planilha" onPress={() => void baixar()} />}
        filtros={
          <>
            <Pilulas
              opcoes={FILTROS.map((f) => ({ ...f, rotulo: f.valor && contagem && !premio ? `${f.rotulo} · ${contagem[f.valor]}` : f.rotulo }))}
              valor={status}
              aoMudar={setStatus}
            />
            <Campo icone="search" placeholder="Buscar pessoa ou prêmio" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          </>
        }
        item={(r) => <CartaoResgateGestao resgate={r} aoAcao={(tipo) => abrir(tipo, r)} />}
        vazio={{ icone: 'receipt-outline', titulo: 'Nenhum resgate', texto: status ? 'Nada com essa situação.' : undefined }}
      />
      <Folha aberta={!!acao} titulo={acao ? TITULO[acao.tipo] : ''} aoFechar={() => setAcao(null)}>
        {acao ? (
          <>
            <Texto variante="legenda" tom="suave">
              {`${acao.resgate.premio.nome} · ${acao.resgate.pessoa.nome} · ${cs(acao.resgate.valor)}`}
            </Texto>
            {acao.tipo === 'RETIRADA' ? (
              <>
                <CampoData rotulo="Retirar até" valor={prazo} aoMudar={setPrazo} atalhos={[3, 7, 15]} />
                <Texto variante="legenda" tom="fraco">
                  A pessoa recebe a notificação de que o prêmio está na SEDE com esse prazo.
                </Texto>
              </>
            ) : (
              <>
                {acao.tipo === 'CANCELADO' ? (
                  <Texto variante="legenda" tom="suave">
                    {`O valor do prêmio (${cs(acao.resgate.valor)}) volta para o saldo da pessoa.`}
                  </Texto>
                ) : null}
                <Campo rotulo="Observação (opcional)" value={observacao} onChangeText={setObservacao} multiline />
              </>
            )}
            <Botao
              titulo={acao.tipo === 'CANCELADO' ? 'Cancelar resgate' : 'Confirmar'}
              variante={acao.tipo === 'CANCELADO' ? 'perigo' : 'primario'}
              tamanho="lg"
              carregando={mudar.isPending || avisar.isPending}
              onPress={concluir}
            />
          </>
        ) : null}
      </Folha>
    </>
  );
}

function CartaoResgateGestao({ resgate: r, aoAcao }: { resgate: ResgateGestao; aoAcao: (t: Acao['tipo']) => void }) {
  const cores = useCores();
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <View className="flex-row items-center gap-3">
        <View style={{ width: 52 }}>
          <FotoPremio uri={r.premio.imagem} altura={52} raio={12} />
        </View>
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2}>
            {r.premio.nome}
          </Texto>
          <Texto variante="legenda" tom="fraco">
            {`${cs(r.valor)} · ${dataHora(r.resgatado_em)}`}
          </Texto>
        </View>
        <Selo texto={r.status_nome} cor={COR_STATUS_RESGATE[r.status] ?? cores.texto3} />
      </View>
      <View className="flex-row items-center gap-2">
        <Icone nome="person-outline" tamanho={16} cor={cores.texto3} />
        <Texto variante="legenda" className="flex-1" numberOfLines={2}>
          {[r.pessoa.nome, r.pessoa.setor, r.pessoa.telefone].filter(Boolean).join(' · ')}
        </Texto>
      </View>
      {r.informacoes.length ? <Informacoes itens={r.informacoes} /> : null}
      {r.retirar_ate ? (
        <Texto variante="legenda" style={{ color: estado.alerta }}>
          {`Retirada avisada: até ${dataCurta(r.retirar_ate)}`}
        </Texto>
      ) : null}
      {r.observacao ? (
        <Texto variante="legenda" tom="suave">
          {r.observacao}
        </Texto>
      ) : null}
      {r.atualizado_por ? (
        <Texto variante="legenda" tom="fraco">
          {`Última ação: ${r.atualizado_por}`}
        </Texto>
      ) : null}
      <View className="flex-row flex-wrap gap-2">
        {r.acoes.aprovar ? <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" onPress={() => aoAcao('APROVADO')} /> : null}
        {r.acoes.avisar_retirada ? (
          <Botao titulo={r.retirar_ate ? 'Mudar retirada' : 'Avisar retirada'} icone="notifications-outline" tamanho="sm" variante="secundario" onPress={() => aoAcao('RETIRADA')} />
        ) : null}
        {r.acoes.entregar ? <Botao titulo="Entregar" icone="bag-check-outline" tamanho="sm" variante="secundario" onPress={() => aoAcao('ENTREGUE')} /> : null}
        {r.acoes.cancelar ? <Botao titulo="Cancelar" icone="close" tamanho="sm" variante="fantasma" onPress={() => aoAcao('CANCELADO')} /> : null}
      </View>
    </Cartao>
  );
}
