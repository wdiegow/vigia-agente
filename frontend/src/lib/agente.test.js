import { describe, expect, it } from 'vitest'
import { mensajeDelAgente, noLeidos, porcentaje, textoObservacion, textoVeredicto } from './agente.js'

describe('agente', () => {
  it('muestra la pregunta del agente como mensaje', () => {
    const mensaje = mensajeDelAgente({ estado: 'esperando_respuesta', pregunta: '¿Qué grabación reviso?' })
    expect(mensaje).toEqual({ de: 'agente', etiqueta: 'Agente · pregunta', texto: '¿Qué grabación reviso?' })
  })

  it('muestra la respuesta final como mensaje', () => {
    expect(mensajeDelAgente({ estado: 'terminado', respuesta: 'Listo.' }).texto).toBe('Listo.')
  })

  it('la aprobación no es un mensaje: va en una tarjeta aparte', () => {
    expect(mensajeDelAgente({ estado: 'esperando_aprobacion', propuesta: {} })).toBeNull()
  })

  it('el error de Gemini tampoco es un mensaje: va en una tarjeta con reintentar', () => {
    expect(mensajeDelAgente({ estado: 'error', error: 'Gemini no respondió.' })).toBeNull()
  })

  it('traduce el veredicto y redondea la confianza', () => {
    expect(textoVeredicto('suspicious')).toBe('sospechoso')
    expect(textoVeredicto('normal')).toBe('normal')
    expect(porcentaje(0.9926)).toBe('99 %')
  })

  it('resume cada tipo de observación', () => {
    expect(textoObservacion({ veredicto: 'suspicious', confianza: 0.9, tramos: [{}, {}] }))
      .toBe('Vigía: sospechoso · confianza 90 % · 2 tramos')
    expect(textoObservacion({ error: 'Todavía no hay un video cargado.' }))
      .toBe('Error: Todavía no hay un video cargado.')
    expect(textoObservacion({ respuesta: 'El usuario cargó un video.' })).toBe('El usuario cargó un video.')
    expect(textoObservacion({ rechazado: 'No se guardó nada.' })).toBe('No se guardó nada.')
    expect(textoObservacion(null)).toBe('Sin observación.')
  })

  it('cuenta los incidentes no vistos sin bajar de cero', () => {
    expect(noLeidos(5, 3)).toBe(2)
    expect(noLeidos(2, 4)).toBe(0)
  })
})
