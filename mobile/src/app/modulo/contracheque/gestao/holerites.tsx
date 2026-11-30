import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { confirmar, escolherPdfs, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { TelaLista, useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, BotaoIcone, Campo, Cartao, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoContracheque, useHoleritesAdmin, usePainelContracheque } from '@/hooks/modulos/contracheque';
import { mensagemDoErro } from '@/services/api';
import { contrachequeAdmin, type HoleriteAdmin } from '@/services/modulos/contracheque';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

type Assinatura = 'todos' | '1' | '0';

/** Todos os contracheques (contracheque/admin_payslips.html): filtros, abrir, reenviar o PDF, excluir um ou o mês. */
export default function HoleritesAdmin() {
  const painel = usePainelContracheque();
  const [ano, setAno] = useState<number | undefined>(undefined);
  const [mes, setMes] = useState<number | undefined>(undefined);
  const [assinatura, setAssinatura] = useState<Assinatura>('todos');
  const { texto, setTexto, busca } = useBuscaAdiada();
  const consulta = useHoleritesAdmin({ q: busca, ano, mes, assinado: assinatura === 'todos' ? undefined : assinatura });
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const resumo = consulta.data?.pages[0]?.resumo;
  const reenviar = useAcaoContracheque(({ id, pdf }: { id: number; pdf: Parameters<typeof contrachequeAdmin.reenviarPdf>[1] }) => contrachequeAdmin.reenviarPdf(id, pdf));
  const excluir = useAcaoContracheque((id: number) => contrachequeAdmin.excluirHolerite(id));
  const excluirMes = useAcaoContracheque(({ m, a }: { m: number; a: number }) => contrachequeAdmin.excluirMes(m, a));
  const nomeMes = painel.data?.meses.find((m) => m.valor === mes)?.rotulo;

  const fim = { onSuccess: (r: { mensagem: string }) => Alert.alert('Pronto', r.mensagem), onError: (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e)) };

  async function trocarPdf(h: HoleriteAdmin) {
    const escolhido = await escolherPdfs(false);
    if (!escolhido?.[0]) return;
    confirmar(
      'Reenviar PDF',
      `Trocar o PDF de ${h.pessoa.nome} (${h.competencia})? ${h.assinado ? 'A assinatura atual deixa de valer e a pessoa assina de novo.' : ''}`,
      'Reenviar',
      () => reenviar.mutate({ id: h.id, pdf: escolhido[0]! }, fim),
      false,
    );
  }

  return (
    <TelaLista
      titulo="Contracheques"
      subtitulo={resumo ? `${resumo.total} · ${resumo.assinados} assinado(s) · ${resumo.pendentes} pendente(s)` : 'Administração'}
      consulta={consulta}
      itens={itens}
      chave={(h) => String(h.id)}
      direita={<BotaoIcone icone="cloud-upload-outline" rotulo="Importar" onPress={() => router.push('/modulo/contracheque/gestao/importar' as Href)} />}
      filtros={
        <>
          <Campo icone="search" placeholder="Nome, nome no PDF ou CPF" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          <Pilulas opcoes={[{ valor: undefined, rotulo: 'Todos os anos' }, ...(painel.data?.anos ?? []).map((a) => ({ valor: a as number | undefined, rotulo: String(a) }))]} valor={ano} aoMudar={setAno} />
          <Pilulas opcoes={[{ valor: undefined, rotulo: 'Todos os meses' }, ...(painel.data?.meses ?? []).map((m) => ({ valor: m.valor as number | undefined, rotulo: m.rotulo }))]} valor={mes} aoMudar={setMes} />
          <Segmentado
            opcoes={[
              { valor: 'todos', rotulo: 'Todos' },
              { valor: '1', rotulo: 'Assinados' },
              { valor: '0', rotulo: 'Pendentes' },
            ]}
            valor={assinatura}
            aoMudar={setAssinatura}
          />
          {ano && mes && resumo?.total ? (
            <Botao
              titulo={`Excluir os ${resumo.total} de ${nomeMes}/${ano}`}
              icone="trash-outline"
              tamanho="sm"
              variante="fantasma"
              carregando={excluirMes.isPending}
              onPress={() =>
                confirmar('Excluir o mês inteiro', `Apaga TODOS os contracheques de ${nomeMes}/${ano} e os PDFs. Não dá para desfazer.`, 'Excluir tudo', () =>
                  excluirMes.mutate({ m: mes, a: ano }, fim),
                )
              }
            />
          ) : null}
        </>
      }
      item={(h) => (
        <Cartao onPress={() => router.push({ pathname: '/modulo/contracheque/[id]', params: { id: String(h.id) } } as unknown as Href)} acessibilidade={`Abrir ${h.pessoa.nome}`} style={{ padding: 16, gap: 8 }}>
          <View className="flex-row items-center gap-2">
            <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
              {h.pessoa.nome}
            </Texto>
            <Selo texto={h.assinado ? 'Assinado' : 'Pendente'} cor={h.assinado ? estado.sucesso : estado.alerta} />
          </View>
          <Texto variante="legenda" tom="suave">
            {[h.competencia, h.liquido ? `Líquido ${reais(h.liquido)}` : null, h.pessoa.setor].filter(Boolean).join(' · ')}
          </Texto>
          {h.nome_no_pdf && h.nome_no_pdf.toLowerCase() !== h.pessoa.nome.toLowerCase() ? (
            <Texto variante="legenda" tom="fraco">
              {`No PDF: ${h.nome_no_pdf}${h.cpf ? ` · CPF ${h.cpf}` : ''}`}
            </Texto>
          ) : null}
          <Texto variante="legenda" tom="fraco">
            {h.assinado ? `Assinado ${dataHora(h.assinado_em)}` : `Enviado ${dataHora(h.enviado_em)}${h.enviado_por ? ` por ${h.enviado_por}` : ''}`}
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            <Botao titulo="Reenviar PDF" icone="refresh-outline" tamanho="sm" variante="secundario" carregando={reenviar.isPending && reenviar.variables?.id === h.id} onPress={() => void trocarPdf(h)} />
            <Botao
              titulo="Excluir"
              icone="trash-outline"
              tamanho="sm"
              variante="fantasma"
              onPress={() => confirmar('Excluir contracheque', `Apagar o contracheque de ${h.pessoa.nome} (${h.competencia}) e o PDF?`, 'Excluir', () => excluir.mutate(h.id, fim))}
            />
          </View>
        </Cartao>
      )}
      vazio={{ icone: 'receipt-outline', titulo: 'Nenhum contracheque', texto: busca || ano || mes ? 'Nada com esses filtros.' : 'Importe os PDFs do mês.' }}
    />
  );
}
