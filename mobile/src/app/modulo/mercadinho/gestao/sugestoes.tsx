import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { Folha, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { TelaLista } from '@/components/modulos/vendas/tela-lista';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useResponderSugestao, useSugestoesGestao } from '@/hooks/modulos/mercadinho';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Sugestao } from '@/services/modulos/mercadinho';
import { abrirNoPortal } from '@/utils/links';
import { tempoRelativo } from '@/utils/formatar';

const FILTROS = [
  { valor: 'PENDENTE', rotulo: 'Em análise' },
  { valor: 'APROVADA', rotulo: 'Aprovadas' },
  { valor: 'RECUSADA', rotulo: 'Não incluídas' },
  { valor: 'todas', rotulo: 'Todas' },
];

const COR = { PENDENTE: estado.alerta, APROVADA: estado.sucesso, RECUSADA: estado.perigo } as const;

/** Sugestões de produto (prizes/sugestoes.html): ver o link e responder; a pessoa recebe a resposta nas notificações. */
export default function SugestoesGestao() {
  const [situacao, setSituacao] = useState('PENDENTE');
  const consulta = useSugestoesGestao(situacao);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const responder = useResponderSugestao();
  const [aberta, setAberta] = useState<{ s: Sugestao; decisao: 'APROVADA' | 'RECUSADA' } | null>(null);
  const [resposta, setResposta] = useState('');
  const cores = useCores();

  const enviar = () => {
    if (!aberta) return;
    responder.mutate(
      { id: aberta.s.id, decisao: aberta.decisao, resposta: resposta.trim() },
      { onSuccess: (r) => (setAberta(null), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );
  };

  return (
    <>
      <TelaLista
        titulo="Sugestões"
        subtitulo="Produtos que os colaboradores pediram"
        consulta={consulta}
        itens={itens}
        chave={(s) => String(s.id)}
        filtros={<Pilulas opcoes={FILTROS} valor={situacao} aoMudar={setSituacao} />}
        item={(s) => (
          <Cartao style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center gap-2">
              <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
                {s.nome || 'Produto sugerido'}
              </Texto>
              <Selo texto={s.status_nome} cor={COR[s.status] ?? cores.texto3} />
            </View>
            <Texto variante="legenda" tom="suave">
              {`${s.pessoa.nome}${s.pessoa.setor ? ` · ${s.pessoa.setor}` : ''} · ${tempoRelativo(s.criado_em)}`}
            </Texto>
            {s.observacao ? <Texto variante="legenda">{s.observacao}</Texto> : null}
            <Texto variante="legenda" tom="fraco" numberOfLines={2} selectable>
              {s.link}
            </Texto>
            {s.resposta ? (
              <Texto variante="legenda" tom="suave">
                {`Resposta${s.analisado_por ? ` de ${s.analisado_por}` : ''}: ${s.resposta}`}
              </Texto>
            ) : null}
            <View className="flex-row flex-wrap gap-2">
              <Botao titulo="Ver produto" icone="open-outline" tamanho="sm" variante="secundario" onPress={() => void abrirNoPortal(s.link, s.nome ?? 'Produto')} />
              {s.status === 'PENDENTE' ? (
                <>
                  <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" onPress={() => (setResposta(''), setAberta({ s, decisao: 'APROVADA' }))} />
                  <Botao titulo="Recusar" icone="close" tamanho="sm" variante="fantasma" onPress={() => (setResposta(''), setAberta({ s, decisao: 'RECUSADA' }))} />
                </>
              ) : null}
            </View>
          </Cartao>
        )}
        vazio={{ icone: 'bulb-outline', titulo: 'Nenhuma sugestão', texto: situacao === 'PENDENTE' ? 'Nada esperando análise.' : undefined }}
      />
      <Folha aberta={!!aberta} titulo={aberta?.decisao === 'APROVADA' ? 'Aprovar sugestão' : 'Não incluir'} aoFechar={() => setAberta(null)}>
        <Texto variante="legenda" tom="suave">
          A pessoa recebe a decisão nas notificações, junto com a resposta.
        </Texto>
        <Campo rotulo="Resposta (opcional)" value={resposta} onChangeText={setResposta} maxLength={500} multiline />
        <Botao titulo="Enviar resposta" tamanho="lg" variante={aberta?.decisao === 'RECUSADA' ? 'perigo' : 'primario'} carregando={responder.isPending} onPress={enviar} />
      </Folha>
    </>
  );
}
