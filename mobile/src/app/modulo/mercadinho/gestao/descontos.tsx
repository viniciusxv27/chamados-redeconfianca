import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { dataDoIso, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { cs } from '@/components/modulos/mercadinho/pecas';
import { TelaLista } from '@/components/modulos/vendas/tela-lista';
import { BotaoIcone, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDescontos } from '@/hooks/modulos/mercadinho';
import { useCores } from '@/providers/tema';

const FILTROS = [
  { valor: 'active', rotulo: 'Ativos' },
  { valor: 'inactive', rotulo: 'Inativos' },
  { valor: 'expired', rotulo: 'Vencidos' },
  { valor: 'all', rotulo: 'Todos' },
];

/** Códigos de desconto (prizes/discount_list.html). */
export default function Descontos() {
  const [status, setStatus] = useState('active');
  const consulta = useDescontos(status);
  const itens = useMemo(() => consulta.data?.pages.flatMap((p) => p.resultados) ?? [], [consulta.data]);
  const cores = useCores();
  const novo = () => router.push('/modulo/mercadinho/gestao/desconto' as Href);

  return (
    <TelaLista
      titulo="Descontos"
      subtitulo="Gestão do Mercadinho"
      consulta={consulta}
      itens={itens}
      chave={(d) => String(d.id)}
      direita={<BotaoIcone icone="add" rotulo="Novo desconto" onPress={novo} />}
      filtros={<Pilulas opcoes={FILTROS} valor={status} aoMudar={setStatus} />}
      item={(d) => (
        <Cartao
          onPress={() => router.push({ pathname: '/modulo/mercadinho/gestao/desconto', params: { id: String(d.id) } } as unknown as Href)}
          acessibilidade={`Editar ${d.nome}`}
          style={{ padding: 16, gap: 8 }}>
          <View className="flex-row items-center gap-2">
            <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
              {d.nome}
            </Texto>
            <Selo texto={d.valido ? 'Válido' : d.ativo ? 'Fora da validade' : 'Inativo'} cor={d.valido ? estado.sucesso : cores.texto3} />
          </View>
          <Texto variante="corpo" style={{ letterSpacing: 1 }}>
            {d.codigo}
          </Texto>
          <Texto variante="legenda" tom="suave">
            {`${d.tipo === 'PERCENTAGE' ? `${d.valor}%` : cs(d.valor)} · ${dataDoIso(d.valido_de)} a ${dataDoIso(d.valido_ate)} · ${d.usos}${d.max_usos ? `/${d.max_usos}` : ''} uso(s)`}
          </Texto>
          {d.categorias.length ? (
            <Texto variante="legenda" tom="fraco">
              {`Só em: ${d.categorias.map((c) => c.nome).join(', ')}`}
            </Texto>
          ) : null}
        </Cartao>
      )}
      vazio={{ icone: 'pricetag-outline', titulo: 'Nenhum desconto', texto: 'Toque em + para criar um código.' }}
    />
  );
}
