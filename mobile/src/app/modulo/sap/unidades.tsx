/** As unidades de uma loja e um produto: serial, depósito e há quanto tempo — o que a loja pede na transferência. */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { abrirProduto, AZUL_SAP, copiar, textoDaRota } from '@/components/modulos/sap/pecas';
import { Botao, Cartao, EstadoVazio, Icone, Segmentado, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useUnidadesSap } from '@/hooks/modulos/sap';

type Modo = 'disponivel' | 'transito';

export default function UnidadesSap() {
  const p = useLocalSearchParams<{ centro: string; material: string; modo?: string; minha?: string; lp?: string }>();
  const lp = textoDaRota(p.lp) === '1';
  const minha = textoDaRota(p.minha);
  const material = textoDaRota(p.material) ?? '';
  const [modo, setModo] = useState<Modo>(textoDaRota(p.modo) === 'transito' ? 'transito' : 'disponivel');
  const q = useUnidadesSap(lp, { centro: textoDaRota(p.centro) ?? '', material, modo, minha });
  const d = q.data;

  return (
    <TelaModulo titulo={d?.loja ?? 'Unidades'} subtitulo={d?.km != null ? `a ${d.km} km` : 'Seriais da loja'} carregando={q.isPending && !d} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      <Segmentado
        opcoes={[
          { valor: 'disponivel', rotulo: 'Disponível' },
          { valor: 'transito', rotulo: 'Em trânsito' },
        ]}
        valor={modo}
        aoMudar={setModo}
      />
      {d ? (
        <>
          <View style={{ gap: 4 }}>
            <Texto variante="titulo3">{d.produto.nome}</Texto>
            <Texto variante="legenda" tom="suave">
              {[d.produto.cor, d.produto.material, d.produto.categoria].filter(Boolean).join(' · ')}
            </Texto>
            <Texto variante="corpoForte">{`${d.quantidade} unidade(s) ${modo === 'transito' ? 'a caminho' : 'livre(s)'}`}</Texto>
          </View>
          {d.unidades.map((u, i) => (
            <Cartao key={`${u.serial}-${i}`} onPress={() => void copiar(u.serial)} acessibilidade={`Copiar o serial ${u.serial}`} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <View className="flex-1" style={{ gap: 2 }}>
                <Texto variante="corpoForte">{u.serial || 'sem serial'}</Texto>
                <Texto variante="legenda" tom="suave">
                  {[u.deposito_nome, u.status, u.desde ? `desde ${u.desde}` : null].filter(Boolean).join(' · ')}
                </Texto>
                {u.dias != null ? <Texto variante="legenda" style={u.dias > 90 ? { color: estado.perigo } : undefined}>{`${u.dias} dia(s) sem movimentar`}</Texto> : null}
              </View>
              <Icone nome="copy-outline" tamanho={18} cor={AZUL_SAP} />
            </Cartao>
          ))}
          {d.sem_serial ? (
            <Texto variante="legenda" tom="suave">
              {`+ ${d.sem_serial} unidade(s) sem serial.`}
            </Texto>
          ) : null}
          {!d.quantidade && !d.unidades.length ? <EstadoVazio icone="cube-outline" titulo="Nenhuma unidade aqui" /> : null}
          <Botao titulo="Preço, Renova e onde tem" icone="pricetag-outline" variante="secundario" onPress={() => abrirProduto(lp, material, minha)} />
        </>
      ) : null}
    </TelaModulo>
  );
}
