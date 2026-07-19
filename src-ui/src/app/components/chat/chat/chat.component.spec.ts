import { provideHttpClient, withInterceptorsFromDi } from '@angular/common/http'
import { provideHttpClientTesting } from '@angular/common/http/testing'
import { ElementRef } from '@angular/core'
import { ComponentFixture, TestBed } from '@angular/core/testing'
import { NavigationEnd, Router } from '@angular/router'
import { RouterTestingModule } from '@angular/router/testing'
import { allIcons, NgxBootstrapIconsModule } from 'ngx-bootstrap-icons'
import { of, Subject } from 'rxjs'
import {
  CHAT_METADATA_DELIMITER,
  ChatService,
} from 'src/app/services/chat.service'
import { DocumentService } from 'src/app/services/rest/document.service'
import { ChatComponent } from './chat.component'

describe('ChatComponent', () => {
  let component: ChatComponent
  let fixture: ComponentFixture<ChatComponent>
  let chatService: ChatService
  let router: Router
  let routerEvents$: Subject<NavigationEnd>
  let mockStream$: Subject<string>

  beforeEach(async () => {
    TestBed.configureTestingModule({
      imports: [
        NgxBootstrapIconsModule.pick(allIcons),
        RouterTestingModule,
        ChatComponent,
      ],
      providers: [
        provideHttpClient(withInterceptorsFromDi()),
        provideHttpClientTesting(),
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(ChatComponent)
    router = TestBed.inject(Router)
    routerEvents$ = new Subject<any>()
    jest
      .spyOn(router, 'events', 'get')
      .mockReturnValue(routerEvents$.asObservable())
    chatService = TestBed.inject(ChatService)
    mockStream$ = new Subject<string>()
    jest
      .spyOn(chatService, 'streamChat')
      .mockReturnValue(mockStream$.asObservable())
    component = fixture.componentInstance

    jest.useFakeTimers()

    fixture.detectChanges()

    component.scrollAnchor.nativeElement.scrollIntoView = jest.fn()
  })

  it('should update documentId on initialization', () => {
    jest.spyOn(router, 'url', 'get').mockReturnValue('/documents/123')
    component.ngOnInit()
    expect(component.documentId()).toBe(123)
  })

  it('should update documentId on navigation', () => {
    component.ngOnInit()
    routerEvents$.next(new NavigationEnd(1, '/documents/456', '/documents/456'))
    expect(component.documentId()).toBe(456)
  })

  it('should return correct placeholder based on documentId', () => {
    component.documentId.set(123)
    expect(component.placeholder).toBe('Ask a question about this document...')
    component.documentId.set(undefined)
    expect(component.placeholder).toBe('Ask a question about a document...')
  })

  it('should send a message and render the streaming response', async () => {
    component.input.set('Hello')
    component.sendMessage()

    expect(component.messages()).toHaveLength(2)
    expect(component.messages()[0].content).toBe('Hello')
    expect(component.loading()).toBe(true)

    mockStream$.next('Hi')
    expect(component.messages()[1].content).toBe('H')
    mockStream$.next('Hi there')
    // advance time to process the typewriter effect
    await jest.runAllTimersAsync()
    await fixture.whenStable()
    expect(component.messages()[1].content).toBe('Hi there')
    expect(
      fixture.nativeElement.querySelector('.chat-messages').textContent
    ).toContain('Hi there')

    mockStream$.complete()
    await jest.runAllTimersAsync()
    await fixture.whenStable()
    expect(component.loading()).toBe(false)
    expect(component.messages()[1].isStreaming).toBe(false)
    expect(fixture.nativeElement.querySelector('#chatInput').disabled).toBe(
      false
    )
  })

  it('should parse references from the metadata trailer without showing it', () => {
    component.input.set('Hello')
    component.sendMessage()

    mockStream$.next(
      `Hi there${CHAT_METADATA_DELIMITER}{"references":[{"id":42,"title":"Bread Recipe"}]}`
    )
    jest.advanceTimersByTime(1000)

    expect(component.messages()[1].content).toBe('Hi there')
    expect(component.messages()[1].references).toEqual([
      { id: 42, title: 'Bread Recipe' },
    ])
  })

  it('should render document reference links under assistant messages', () => {
    component.input.set('Hello')
    component.sendMessage()

    mockStream$.next(
      `Hi there${CHAT_METADATA_DELIMITER}{"references":[{"id":42,"title":"Bread Recipe"}]}`
    )
    jest.advanceTimersByTime(1000)
    fixture.detectChanges()

    const link = fixture.nativeElement.querySelector('.chat-references a')
    expect(link.textContent).toContain('Bread Recipe')
    expect(link.getAttribute('href')).toContain('/documents/42')
  })

  it('should remove delimiter fragments that were already streamed', () => {
    component.input.set('Hello')
    component.sendMessage()

    mockStream$.next(`Hi there${CHAT_METADATA_DELIMITER.slice(0, 8)}`)
    jest.advanceTimersByTime(1000)
    expect(component.messages()[1].content).toBe(
      `Hi there${CHAT_METADATA_DELIMITER.slice(0, 8)}`
    )

    mockStream$.next(
      `Hi there${CHAT_METADATA_DELIMITER}{"references":[{"id":42,"title":"Bread Recipe"}]}`
    )
    jest.advanceTimersByTime(1000)

    expect(component.messages()[1].content).toBe('Hi there')
    expect(component.messages()[1].references).toEqual([
      { id: 42, title: 'Bread Recipe' },
    ])
  })

  it('should handle errors during streaming', () => {
    component.input.set('Hello')
    component.sendMessage()

    mockStream$.error('Error')
    expect(component.messages()[1].content).toContain(
      '⚠️ Error receiving response.'
    )
    expect(component.loading()).toBe(false)
  })

  it('should enqueue typewriter chunks correctly', () => {
    const message = { content: '', role: 'assistant', isStreaming: true }
    component.enqueueTypewriter(null, message as any) // coverage for null
    component.enqueueTypewriter('Hello', message as any)
    expect(component['typewriterBuffer']).toHaveLength(4)
  })

  it('should scroll to bottom after sending a message', () => {
    const scrollSpy = jest.spyOn(
      ChatComponent.prototype as any,
      'scrollToBottom'
    )
    component.input.set('Test')
    component.sendMessage()
    expect(scrollSpy).toHaveBeenCalled()
  })

  it('should focus chat input when dropdown is opened', () => {
    const focus = jest.fn()
    component.chatInput = {
      nativeElement: { focus: focus },
    } as unknown as ElementRef<HTMLInputElement>

    component.onOpenChange(true)
    jest.advanceTimersByTime(15)
    expect(focus).toHaveBeenCalled()
  })

  it('should send message on Enter key press', () => {
    jest.spyOn(component, 'sendMessage')
    const event = new KeyboardEvent('keydown', { key: 'Enter' })
    component.searchInputKeyDown(event)
    expect(component.sendMessage).toHaveBeenCalled()
  })

  it('should not send message on Enter key press while composing with IME', () => {
    jest.spyOn(component, 'sendMessage')
    const event = new KeyboardEvent('keydown', {
      key: 'Enter',
      isComposing: true,
    })
    component.searchInputKeyDown(event)
    expect(component.sendMessage).not.toHaveBeenCalled()
  })

  it('should append the saved detailed summary without streaming when ready', () => {
    const documentService = TestBed.inject(DocumentService)
    const getAiSummarySpy = jest.spyOn(documentService, 'getAiSummary').mockReturnValue(
      of({
        analysis_status: 'ready',
        detailed_summary: 'This is the saved summary.',
        short_summary: 'Short',
        generated_at: '2026-01-01T00:00:00Z',
        stale: false,
      })
    )
    const streamSpy = jest.spyOn(chatService, 'streamChat')
    component.documentId.set(123)

    component.showSavedSummary()

    expect(getAiSummarySpy).toHaveBeenCalledWith(123)
    expect(streamSpy).not.toHaveBeenCalled()
    expect(component.messages()).toHaveLength(1)
    expect(component.messages()[0]).toEqual(
      expect.objectContaining({
        role: 'assistant',
        content: 'This is the saved summary.',
      })
    )
    expect(component.loading()).toBe(false)
  })

  it('should append a stale saved summary without streaming', () => {
    const documentService = TestBed.inject(DocumentService)
    jest.spyOn(documentService, 'getAiSummary').mockReturnValue(
      of({
        analysis_status: 'stale',
        detailed_summary: 'Outdated but still useful.',
        short_summary: 'Short',
        generated_at: '2026-01-01T00:00:00Z',
        stale: true,
      })
    )
    component.documentId.set(123)

    component.showSavedSummary()

    expect(component.messages()[0].content).toBe('Outdated but still useful.')
  })

  it('should append an availability message for a pending document instead of an empty summary', () => {
    const documentService = TestBed.inject(DocumentService)
    jest.spyOn(documentService, 'getAiSummary').mockReturnValue(
      of({
        analysis_status: 'pending',
        detailed_summary: '',
        short_summary: '',
        generated_at: null,
        stale: false,
      })
    )
    component.documentId.set(123)

    component.showSavedSummary()

    expect(component.messages()).toHaveLength(1)
    expect(component.messages()[0].content).not.toBe('')
    expect(component.messages()[0].content.length).toBeGreaterThan(0)
  })

  it('should not call getAiSummary when there is no documentId', () => {
    const documentService = TestBed.inject(DocumentService)
    const getAiSummarySpy = jest.spyOn(documentService, 'getAiSummary')
    component.documentId.set(undefined)

    component.showSavedSummary()

    expect(getAiSummarySpy).not.toHaveBeenCalled()
  })
})
