/**
 * Gestão de metas — o /gestao-metas/ no celular: as competências (mês da meta), da mais nova
 * para a mais antiga. Abrir uma competência mostra a meta de cada loja, pilar a pilar.
 * Daqui também: abrir competência nova (Editor), importar dados, lojas e acessos (SUPERADMIN) — tudo
 * pelas views do portal.
 */
import * as Haptics from 'expo-haptics';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { CartaoImportacao, mesValido } from '@/components/modulos/gestao_metas/gestao';
import { Botao, Campo, Cartao, Entrada, EstadoVazio, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAbrirCompetencia, useInicioGestaoMetas } from '@/hooks/modulos/gestao_metas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { comAlfa } from '@/utils/formatar';

function Atalho({ icone, titulo, texto, cor, aoTocar }: { icone: NomeIcone; titulo: string; texto: string; cor: string; aoTocar: () => void }) {
  const cores = useCores();
  return (
    <Cartao onPress={aoTocar} acessibilidade={titulo} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
      <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: comAlfa(cor, 0.13), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={icone} tamanho={19} cor={cor} />
      </View>
      <View className="flex-1">
        <Texto variante="corpoForte">{titulo}</Texto>
        <Texto variante="legenda" tom="fraco">
          {texto}
        </Texto>
      </View>
      <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
    </Cartao>
  );
}

export default function GestaoMetas() {
  const cores = useCores();
  const { data, isPending, error, refetch, isRefetching } = useInicioGestaoMetas();
  const abrir = useAbrirCompetencia();
  const [mes, setMes] = useState('');
  const abertas = data?.competencias.filter((c) => !c.fechada).length ?? 0;
  const mesDigitado = mes || data?.sugestao || '';

  function abrirCompetencia() {
    if (!mesValido(mesDigitado)) {
      Alert.alert('Mês inválido', 'Use o formato AAAA-MM, por exemplo 2026-12.');
      return;
    }
    abrir.mutate(mesDigitado, {
      onSuccess: (r) => {
        if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        setMes('');
        router.push({ pathname: '/modulo/gestao_metas/[codigo]', params: { codigo: r.codigo } } as unknown as Href);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }

  return (
    <TelaModulo
      titulo="Gestão de metas"
      subtitulo={data ? `Seu acesso: ${data.papel_rotulo}` : 'Meta do mês de cada loja'}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}>
      {data ? (
        <>
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Competências abertas" valor={String(abertas)} icone="flag-outline" cor={marca[500]} />
            <Indicador rotulo="Lojas ativas" valor={String(data.lojas_ativas)} icone="storefront-outline" cor={estado.info} />
          </View>

          {data.pode_editar ? (
            <Cartao style={{ padding: 16, gap: 12 }}>
              <View className="gap-1">
                <Texto variante="titulo3">Abrir uma competência</Texto>
                <Texto variante="legenda" tom="suave">
                  A janela anda sozinha: últimos 4 meses, o mesmo mês do ano passado e a meta do mês anterior. Consultores e decisão da Fixa vêm do mês anterior.
                </Texto>
              </View>
              <Campo rotulo="Mês da meta (AAAA-MM)" icone="calendar-outline" value={mesDigitado} onChangeText={setMes} placeholder={data.sugestao} autoCapitalize="none" autoCorrect={false} keyboardType="numbers-and-punctuation" ajuda={mes ? undefined : `Sugestão: ${data.sugestao_rotulo}`} />
              <Botao titulo="Abrir" icone="add" onPress={abrirCompetencia} carregando={abrir.isPending} />
            </Cartao>
          ) : null}

          <View className="gap-2.5">
            <Atalho icone="cloud-upload-outline" titulo="Importar dados" texto="Bases, banco de vendas, meta da Vivo e planilha antiga" cor={marca[500]} aoTocar={() => router.push('/modulo/gestao_metas/importar' as Href)} />
            <Atalho icone="storefront-outline" titulo="Lojas" texto="PDV rede, PDV Vivo, outros nomes, setor, região e ordem" cor={estado.info} aoTocar={() => router.push('/modulo/gestao_metas/lojas' as Href)} />
            {data.e_superadmin ? (
              <Atalho icone="shield-checkmark-outline" titulo="Acessos" texto="Quem entra no módulo e com qual papel" cor="#7C3AED" aoTocar={() => router.push('/modulo/gestao_metas/acessos' as Href)} />
            ) : null}
          </View>

          <Texto variante="titulo3">Competências</Texto>
          {data.competencias.length ? (
            data.competencias.map((c, i) => (
              <Entrada key={c.codigo} indice={i < 8 ? i : 0}>
                <Cartao
                  onPress={() => router.push({ pathname: '/modulo/gestao_metas/[codigo]', params: { codigo: c.codigo } } as unknown as Href)}
                  acessibilidade={`Competência ${c.rotulo}`}
                  style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 14 }}>
                  <View style={{ width: 46, height: 46, borderRadius: 14, backgroundColor: comAlfa(c.fechada ? '#6B7280' : marca[500], 0.13), alignItems: 'center', justifyContent: 'center' }}>
                    <Icone nome={c.fechada ? 'lock-closed-outline' : 'calendar-outline'} tamanho={21} cor={c.fechada ? '#6B7280' : marca[500]} />
                  </View>
                  <View className="flex-1 gap-1">
                    <Texto variante="corpoForte">{c.rotulo.charAt(0).toUpperCase() + c.rotulo.slice(1)}</Texto>
                    <Texto variante="legenda" tom="fraco">
                      {c.metas ? `${c.metas} metas lançadas` : 'Nenhuma meta lançada'}
                      {c.observacao ? ` · ${c.observacao}` : ''}
                    </Texto>
                  </View>
                  <Selo texto={c.status_nome} cor={c.fechada ? '#6B7280' : estado.sucesso} />
                  <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="flag-outline" titulo="Nenhuma competência" texto="Comece importando a planilha antiga (traz o histórico e as metas) ou abra o mês acima." />
          )}

          <Cartao style={{ padding: 16, gap: 10 }}>
            <Texto variante="titulo3">Realizado guardado</Texto>
            <Texto variante="legenda" tom="suave">
              Meses com realizado (lojas × pilares):
            </Texto>
            {data.meses_com_dado.length ? (
              <View className="flex-row flex-wrap gap-2">
                {data.meses_com_dado.map((m) => (
                  <Selo key={m.mes} texto={`${m.rotulo} · ${m.n}`} cor={marca[500]} ponto={false} />
                ))}
              </View>
            ) : (
              <Texto variante="legenda" tom="fraco">
                Nenhum ainda.
              </Texto>
            )}
          </Cartao>

          {data.importacoes.length ? (
            <>
              <Texto variante="titulo3">Últimas importações</Texto>
              {data.importacoes.map((imp) => (
                <CartaoImportacao key={imp.id} imp={imp} />
              ))}
            </>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
