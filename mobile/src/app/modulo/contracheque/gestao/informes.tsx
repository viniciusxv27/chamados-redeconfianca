import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { confirmar, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, BotaoIcone, Campo, Cartao, Texto } from '@/components/ui';
import { useAcaoContracheque, useInformesAdmin, usePainelContracheque } from '@/hooks/modulos/contracheque';
import { mensagemDoErro } from '@/services/api';
import { contrachequeAdmin } from '@/services/modulos/contracheque';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

/** Informes de rendimentos de todos (contracheque/admin_income_reports.html): buscar, abrir, excluir um ou o ano. */
export default function InformesAdmin() {
  const painel = usePainelContracheque();
  const [ano, setAno] = useState<number | undefined>(undefined);
  const { texto, setTexto, busca } = useBuscaAdiada();
  const consulta = useInformesAdmin({ q: busca, ano });
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const total = consulta.data?.pages[0]?.total ?? 0;
  const excluir = useAcaoContracheque((id: number) => contrachequeAdmin.excluirInforme(id));
  const excluirAno = useAcaoContracheque((a: number) => contrachequeAdmin.excluirInformesDoAno(a));
  const fim = { onSuccess: (r: { mensagem: string }) => Alert.alert('Pronto', r.mensagem), onError: (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e)) };

  return (
    <TelaLista
      titulo="Informes de rendimentos"
      subtitulo="Administração"
      consulta={consulta}
      itens={itens}
      chave={(r) => String(r.id)}
      direita={
        <BotaoIcone icone="cloud-upload-outline" rotulo="Importar informes" onPress={() => router.push({ pathname: '/modulo/contracheque/gestao/importar', params: { modo: 'informes' } } as unknown as Href)} />
      }
      filtros={
        <>
          <Campo icone="search" placeholder="Nome, nome no PDF ou CPF" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          <Pilulas opcoes={[{ valor: undefined, rotulo: 'Todos os anos' }, ...(painel.data?.anos_informe ?? []).map((a) => ({ valor: a as number | undefined, rotulo: `Ano-base ${a}` }))]} valor={ano} aoMudar={setAno} />
          {ano && total && !busca ? (
            <Botao
              titulo={`Excluir os ${total} informes de ${ano}`}
              icone="trash-outline"
              tamanho="sm"
              variante="fantasma"
              carregando={excluirAno.isPending}
              onPress={() => confirmar('Excluir o ano inteiro', `Apaga TODOS os informes do ano-base ${ano} e os PDFs. Não dá para desfazer.`, 'Excluir tudo', () => excluirAno.mutate(ano, fim))}
            />
          ) : null}
        </>
      }
      item={(r) => (
        <Cartao onPress={() => router.push({ pathname: '/modulo/contracheque/informe/[id]', params: { id: String(r.id) } } as unknown as Href)} acessibilidade={`Abrir ${r.pessoa.nome}`} style={{ padding: 16, gap: 6 }}>
          <Texto variante="corpoForte" numberOfLines={1}>
            {r.pessoa.nome}
          </Texto>
          <Texto variante="legenda" tom="suave">
            {`Ano-base ${r.ano_base} · rendimentos ${reais(r.total_rendimentos)} · IRRF ${reais(r.irrf)}`}
          </Texto>
          <Texto variante="legenda" tom="fraco">
            {`Enviado ${dataHora(r.enviado_em)}${r.enviado_por ? ` por ${r.enviado_por}` : ''}`}
          </Texto>
          <View className="flex-row">
            <Botao
              titulo="Excluir"
              icone="trash-outline"
              tamanho="sm"
              variante="fantasma"
              onPress={() => confirmar('Excluir informe', `Apagar o informe ${r.ano_base} de ${r.pessoa.nome} e o PDF?`, 'Excluir', () => excluir.mutate(r.id, fim))}
            />
          </View>
        </Cartao>
      )}
      vazio={{ icone: 'document-text-outline', titulo: 'Nenhum informe', texto: busca || ano ? 'Nada com esses filtros.' : 'Importe os PDFs dos informes.' }}
    />
  );
}
